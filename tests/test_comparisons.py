"""Comparison design, fairness, result semantics and multi-user boundaries."""
from copy import deepcopy
import time

from fastapi.testclient import TestClient
import pytest

from polar_sim import comparisons
from polar_sim.backup_service import capture, pack, restore
from polar_sim.engine import Engine
from polar_sim.generator import generate
from polar_sim.store import Store
from polar_sim.web import create_app
from test_accounts import setup, post, login, create as user
from test_measurements import registered, design


def request_for(store):
    code=store.import_codes(generate(dict(N=32,payload=16,method='5g')))[0]
    return dict(name='SCL 1 vs 4',axis='decoder',start=False,baseline=1,
                common=dict(code_id=code['code_hash'],timing=dict(warmup=1,repeats=2),snrs=[2.,0],
                            max_frames=27,seed='9223372036854775807',chunk_size=16,batch_size=7),
                variants=[dict(label='SC',list_size=1),dict(label='SCL',list_size=4)],
                metrics=['FER','BER','decoder.time_us','scl_pruned','design.rate'])


def test_authorization_preview_publication_and_edits(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        store=app.state.store
        user(client,'peer')
        user(client,'viewer','guest')
        body=request_for(store)
        data=post(client,'comparisons/preview',**body)
        assert not store.sequences()
        assert data['tasks_count']==4 and data['total_frames']==108
        plan=data['comparison']
        assert plan['isolated'] and plan['identical_streams']
        body['plan_hash']=plan['plan_hash']
        old=deepcopy(body)
        old['common']['seed']=9
        assert client.post('/api/comparisons',json=old).status_code==400
        seq=post(client,'comparisons',**body)
        sid=seq['id']
        assert seq['status']=='paused' and seq['task_type']=='comparison'
        for job in store.get_sequence(sid)['tasks']:
            assert job['task_type']=='comparison' and job['config']['adaptive'] is False
            with pytest.raises(ValueError):store.delete('task',job['id'])
            with pytest.raises(ValueError):app.state.engine.update_budgets(job['id'],dict(budget=dict(max_frames=3)))
        with pytest.raises(ValueError):store.create_batch(sid,[body['common']['code_id']],[8],{})
        before=client.get('/api/comparisons/'+sid).json()
        assert before['series'][0]['points'][0]['metrics']['FER']['delta'] is None
        assert before['series'][1]['points'][0]['metrics']['design.rate']['ratio']==1
        login(client,'peer@example.test')
        assert client.get('/api/comparisons/'+sid).status_code==404
        assert client.get('/api/statistics/curves?sequences='+sid).status_code==404
        assert client.post('/api/comparisons/preview',json=body).status_code==400
        login(client,'viewer@example.test')
        assert client.post('/api/comparisons',json=body).status_code==403


def test_different_channels_and_incompatible_outputs(tmp_path):
    store=Store(tmp_path)
    body=request_for(store)
    body.update(axis='channel',fairness='paired',variants=[{},dict(channel=dict(model='rayleigh'))])
    with pytest.raises(ValueError,match='同流'):comparisons.create(store,body)
    body.update(fairness='seed',metrics=['FER','channel.custom'])
    assert comparisons.create(store,body,preview=True)['invalid_metrics']==['channel.custom']
    with pytest.raises(ValueError,match='单位'):comparisons.create(store,body)
    for bad in [dict(seed=99),dict(adaptive=True),dict(decoder='scl_fast'),dict(list_size=5)]:
        with pytest.raises(ValueError):comparisons.create(store,dict(body,variants=[bad,{}]))
    body['metrics']=['FER','channel.time_us']
    seq=comparisons.create(store,body)
    assert seq['comparison']['identical_streams'] is False
    assert not store.reload()['errors']
    assert len(comparisons.series_data(store,[seq['id']])['series'])==2


def test_design_and_pipeline_validation(tmp_path):
    store=Store(tmp_path)
    body=request_for(store)
    other=store.import_codes(generate(dict(N=32,payload=15,method='5g')))[0]
    body.update(axis='design',variants=[{},dict(code_id=other['code_hash'])])
    with pytest.raises(ValueError,match='同流'):comparisons.create(store,body)
    body.update(fairness='seed',axis='pipeline')
    for bad in [dict(variants=[{},{}]),dict(variants=[{}]),dict(baseline=2),
                dict(common=dict(body['common'],batch_size=20)),dict(isolated='no'),
                dict(common=dict(body['common'],snrs=[2.,2.])),dict(metrics=[])]:
        with pytest.raises(ValueError):comparisons.create(store,dict(body,**bad))
    seq=comparisons.create(store,body)
    assert seq['tasks_count']==4
    store.delete('sequence',seq['id'])
    assert not store.sequences()


def test_custom_metrics(registered,tmp_path):
    store=Store(tmp_path/'custom')
    code=store.import_codes(design())[0]
    b=dict(common=dict(code_id=code['code_hash'],decoder='sum_demo',decoder_version='1.1.0'),
           axis='channel',metrics=['design.distance','decoder.margin','channel.flips'],
           variants=[dict(channel=dict(model='bsc_demo',version='1.1.0',parameters=dict(p=p))) for p in [.1,.2]])
    report=comparisons.create(store,b,preview=True)
    assert not report['invalid_metrics']
    b['variants'][0]={'channel':dict(model='awgn')}
    assert comparisons.create(store,b,preview=True)['invalid_metrics']==['channel.flips']


@pytest.mark.parametrize('mode',['thread','process'])
def test_isolated_engine_rotation_and_resume(tmp_path,mode):
    store=Store(tmp_path)
    engine=Engine(store)
    engine.set_resources(dict(mode=mode,workers=min(2,len(engine.baseline_cpus))))
    b=request_for(store)
    sid=comparisons.create(store,b)['id']
    sequence=store.get_sequence(sid)
    order=[]
    try:
        engine.resume_sequence(sid)
        limit=time.monotonic()+30
        while time.monotonic()<limit:
            engine.tick()
            assert not engine.error
            if engine.pending:
                assert len(engine.pending)==1 and engine.isolation_future in engine.pending
                task_id,_,chunk=next(iter(engine.pending.values()))
                job=store._rows[task_id]
                step=chunk,job['point_index'],job['variant']
                if not order or order[-1]!=step:order.append(step)
            if store.get_sequence(sid)['status']=='completed':break
            time.sleep(.01)
        assert store.get_sequence(sid)['total_frames']==108
        assert order==[(k,j,(i+k+j)%2) for k in range(2) for j in range(2) for i in range(2)]
        data=comparisons.series_data(store,[sid])
        a,b=data['series']
        for p,q in zip(a['points'],b['points'],strict=True):
            assert p['frames']==27 and p['stream']==q['stream']
            for key in sequence['comparison']['metrics']:
                m,r=p['metrics'][key],q['metrics'][key]
                assert m['delta']==m['value']-r['value']
                assert m['ratio']==(m['value']/r['value'] if r['value'] else None)
        assert store.reload()['errors']==[]
        assert comparisons.series_data(store,[sid])==data
        if mode=='thread':
            backup=capture(store,[sid])[0]
            restored=restore(store,pack(store,backup))['restored'][0]
            again=comparisons.series_data(store,[restored['id']])
            assert again['comparison']==data['comparison']
            for arm1,arm2 in zip(again['series'],data['series'],strict=True):
                assert [p['metrics'] for p in arm1['points']]==[p['metrics'] for p in arm2['points']]
    finally:
        if engine.pool:engine.pool.shutdown()
        engine.stop()


def test_invalid_preview_and_failed_publication_leave_no_jobs(tmp_path,monkeypatch):
    store=Store(tmp_path)
    body=request_for(store)
    def fail(_):
        raise OSError('simulated write failure')
    monkeypatch.setattr(store,'_persist_new_groups',fail)
    with pytest.raises(OSError):comparisons.create(store,body)
    assert not store.sequences()
    assert not store.reload()['errors'] and not store._rows
