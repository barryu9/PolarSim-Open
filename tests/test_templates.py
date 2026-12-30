"""Personal, revisioned experiment templates and frozen execution plans."""
from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from polar_sim import experiments, templates
from polar_sim.backup_service import capture,pack,restore
from polar_sim.generator import generate
from polar_sim.store import Store
from polar_sim.web import create_app
from test_accounts import setup, post, create, login


def personal():
    return dict(name='My QAM',recipe=deepcopy(templates.catalog()['uncoded-qam']['recipe']),
                editable=['snrs','seed','budget','waveform_parameters'])


def definition(item):
    return {k:v for k,v in item.items() if k in templates.RECIPE}


def test_builtins_validate_and_execute_with_no_prior_library(tmp_path):
    store=Store(tmp_path)
    assert len(templates.list_items(store)['items'])>=8
    for name,spec in templates.catalog().items():
        checked=templates.check(store,definition(spec))
        assert bool(checked['open_code'])==('code_ids' in spec['editable'])
        assert not checked['preview']['invalid_metrics']
    assert not store.codes() and not store.sequences()
    c=store.import_codes(generate(dict(N=128,payload=64)))[0]
    ldpc=store.import_codes(generate(dict(design='ldpc_ira',parameters=dict(length=64,dimension=32))))[0]
    for key,spec in templates.catalog().items():
        values=dict(snrs=[0,2],seed='9223372036854775807',budget=dict(max_frames=1200))
        if 'snrs' not in spec['editable']:
            assert spec['recipe']['config']['channel']['model'] in ('llr-input','iq_loopback')
            values.pop('snrs')
        if 'code_ids' in spec['editable']:
            values['code_ids']=[(ldpc if key=='ldpc' else c)['code_hash']]
        body=dict(values=values,start=False)
        preview=templates.launch(store,key,body,preview=True)
        created=templates.launch(store,key,dict(body,plan_hash=preview['plan_hash']),preview=False)
        assert created['tasks_count']==preview['tasks_count']
        assert created['template']==preview['template']
        assert created['template']['revision']==1 and created['template']['id']==key
        tasks=store.get_sequence(created['id'])['tasks']
        assert all(t['status']=='paused' and t['config']['seed']==values['seed'] for t in tasks)
        copy=templates.from_sequence(store,dict(sequence_id=created['id']))
        copy=templates.save(store,copy)
        again=templates.launch(store,copy['id'],{},preview=True)
        assert again['tasks_count']==len(tasks)
        assert again['metrics']==preview['metrics']
        if key=='waveforms':
            clone=templates.launch(store,copy['id'],{},preview=False)
            other=store.get_sequence(clone['id'])['tasks']
            assert [t['config'] for t in tasks]==[t['config'] for t in other]


def test_versions_guards_and_recovery(tmp_path):
    store=Store(tmp_path)
    draft=personal()
    first=templates.save(store,draft)
    key=first['id']
    body=dict(values={'waveform_parameters':{'modulation':'qam64'}},start=False)
    before=templates.launch(store,key,body,preview=True)
    with pytest.raises(ValueError):templates.launch(store,key,dict(values={'source_bits':7}),preview=False)
    with pytest.raises(ValueError):templates.launch(store,key,dict(values={'budget':{'decoder':'scl_fast'}}),preview=False)
    with pytest.raises(ValueError):templates.archive(store,'polar-sci',dict(revision=1,archived=True))
    with pytest.raises(ValueError):templates.save(store,dict(draft,id='uncoded-qam',revision=1))
    bad=definition(first)
    bad['pins'][0]['sha256']='0'*64
    with pytest.raises(ValueError):templates.save(store,bad)
    second=templates.save(store,dict(draft,id=key,name='New name',revision=1))
    assert second['revision']==2 and templates.get(store,key,1)['name']=='My QAM'
    with pytest.raises(ValueError):templates.save(store,dict(draft,id=key,revision=1))
    with pytest.raises(ValueError):templates.launch(store,key,dict(body,plan_hash=before['plan_hash']),preview=False)
    assert not store.sequences()
    published=templates.launch(store,key,dict(body,revision=1,plan_hash=before['plan_hash']),preview=False)
    templates.archive(store,key,dict(revision=2,archived=True))
    with pytest.raises(ValueError):templates.launch(store,key,body,preview=False)
    seq=store.get_sequence(published['id'])
    assert seq['template']['name']=='My QAM'
    assert seq['tasks'][0]['config']['channel']['waveform']['parameters']['modulation']=='qam64'
    copied=restore(store,pack(store,capture(store,[published['id']])[0]))['restored'][0]
    assert copied['template']==published['template']
    templates.archive(store,key,dict(revision=2,archived=False))
    assert templates.launch(store,key,body,preview=True)['template']['name']=='New name'
    assert len(templates.details(Store(tmp_path),key)['history'])==2


def test_guest_template_does_not_grant_import_or_compute(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        user=create(client,'builder')
        guest=create(client,'viewer',group='guest')
        login(client,guest['email'])
        draft=personal()
        check=post(client,'templates/check',**draft)
        result=post(client,'templates',**check['definition'])
        key=result['id']
        assert client.get('/api/templates/'+key).is_success
        assert post(client,'templates/'+key+'/preview')['tasks_count']==3
        for path in (f'templates/{key}/create','experiments','programs/import'):
            assert client.post('/api/'+path,json={}).status_code==403
        login(client,user['email'])
        assert key not in client.get('/api/templates').text
        assert client.get('/api/templates/'+key).status_code==404
        assert client.post('/api/templates/'+key+'/preview',json={}).status_code==404
        assert client.post('/api/templates',json=dict(draft,id=key,revision=1)).status_code==404
        new=post(client,'templates',**check['definition'])
        path='templates/'+new['id']
        opts=dict(start=False,values=dict(snrs=[1.5],budget=dict(max_frames=43)))
        preview=post(client,path+'/preview',**opts)
        seq=post(client,path+'/create',plan_hash=preview['plan_hash'],**opts)
        assert seq['tasks_count']==1 and seq['template']['id']==new['id']
        assert client.post('/api/programs/import',json={}).status_code==403
        login(client)
        assert new['id'] not in client.get('/api/templates').text
        assert client.post('/api/templates/from-sequence',json=dict(sequence_id=seq['id'])).status_code==404

def test_multi_axis_recipe_copied_with_typed_controls(tmp_path):
    from polar_sim.comparisons import series_data
    store=Store(tmp_path)
    chosen=store.import_codes([generate(dict(N=64,payload=k)) for k in (16,32)])
    keys=[c['code_hash'] for c in chosen]
    recipe=dict(task_type='statistics',code_ids=keys,config=dict(snrs=[0,1],seed='9007199254740993',
        max_frames=25,batch_size=3,chunk_size=10,adaptive=False,timing=dict(warmup=0,repeats=2)),
        channels=[dict(model='awgn'),dict(model='rayleigh',fading='frame',modulation='qpsk')],
        list_sizes=[1,4],metrics=['decoder.time_us','BER'],start=False)
    result=experiments.create(store,recipe)
    draft=templates.from_sequence(store,dict(sequence_id=result['id']))
    revised=templates.save(store,draft)
    created=templates.launch(store,revised['id'],{},preview=False)
    assert created['tasks_count']==16
    data=series_data(store,[created['id']])
    assert data['selected_metrics']==recipe['metrics']
    a,b=[store.get_sequence(t['id'])['tasks'] for t in (result,created)]
    def key(t):
        return t['codes'][0]['code_hash'],t['channel_id'],t['config']['list_size'],t['config']['snrs'][0]
    assert {key(t):t['config'] for t in a}=={key(t):t['config'] for t in b}
    store.delete('task',a[2]['id'])
    with pytest.raises(ValueError,match='完整扫描'):
        templates.from_sequence(store,dict(sequence_id=result['id']))
    focus=templates.from_sequence(store,dict(sequence_id=result['id'],task_id=a[0]['id']))
    assert templates.check(store,focus)['preview']['tasks_count']==1


def test_unbound_and_missing_program_validation(tmp_path):
    store=Store(tmp_path)
    raw=definition(templates.catalog()['polar-sc'])
    assert templates.check(store,raw)['open_code']
    with pytest.raises(ValueError):templates.save(store,dict(raw,editable=[]))
    with pytest.raises(ValueError):templates.save(store,dict(raw,program='ignore'))
    for bad in (dict(snrs=[True]),dict(unknown=1),dict(seed=2**53+3),dict(batch_size=10,chunk_size=5)):
        invalid=deepcopy(raw)
        invalid['recipe']['config'].update(bad)
        with pytest.raises(ValueError):templates.save(store,invalid)
    raw['recipe']['metrics']=['no_such_key']
    assert templates.check(store,raw,draft=True)['preview']['invalid_metrics']==['no_such_key']
    with pytest.raises(ValueError):templates.save(store,raw)
    sig=personal()
    sig['recipe']['config']['waveform']['model']='no_such_waveform'
    with pytest.raises(ValueError):templates.save(store,sig)
    with pytest.raises(KeyError):templates.get(store,'../other')
    assert not store.sequences() and not store.codes()


def test_template_creation_does_not_silently_change_batch_or_versions(tmp_path):
    store=Store(tmp_path)
    recipe=personal()
    recipe['editable'].extend(['source_bits','batch'])
    template=templates.save(store,recipe)
    body=dict(values=dict(source_bits=192,batch=dict(batch_size=5,chunk_size=17),
              waveform_parameters=dict(modulation='qam256'),budget=dict(max_frames=22),snrs=[3]),start=False)
    first=templates.launch(store,template['id'],body,preview=True)
    wrong=deepcopy(body)
    wrong.update(plan_hash=first['plan_hash'])
    wrong['values']['snrs']=[4]
    with pytest.raises(ValueError):templates.launch(store,template['id'],wrong,preview=False)
    seq=templates.launch(store,template['id'],dict(body,plan_hash=first['plan_hash']),preview=False)
    [t]=store.get_sequence(seq['id'])['tasks']
    assert t['config']['channel']['geometry']['samples']==24
    assert t['config']['batch_size']==5 and t['config']['chunk_size']==17
    assert t['config']['channel']['waveform']['parameters']['modulation']=='qam256'
    assert templates.get(store,template['id'])['recipe']['config']['source_bits']==128

@pytest.mark.parametrize('lang',['zh-CN','en'])
def test_manual_api_example_can_run_without_a_code_or_prior_state(tmp_path,lang):
    import json,re
    from pathlib import Path
    text=(Path(__file__).resolve().parents[1]/f'API.{lang}.md').read_text('utf8')
    definition,launch=[json.loads(word) for word in re.findall(r'`(\{.*?\})`',text)
                       if word.startswith(('{"name":"QPSK","recipe":','{"revision":1,"start":false,"values":'))]
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        draft=post(client,'templates/check',**definition)
        saved=post(client,'templates',**draft['definition'])
        url='templates/'+saved['id']
        preview=post(client,url+'/preview',**launch)
        seq=post(client,url+'/create',plan_hash=preview['plan_hash'],**launch)
        assert seq['tasks_count']==2 and seq['template']['name']=='QPSK'
        assert seq['status']=='paused' and not app.state.store.codes()
        assert all(t['config']['max_frames']==256 for t in app.state.store.get_sequence(seq['id'])['tasks'])


def test_formal_json_input_errors_are_not_internal_errors(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        key=post(client,'templates',**personal())['id']
        for fields in [dict(id=[]),dict(editable=[{}]),dict(recipe=dict(task_type='statistics',config={'snrs':[{}]})),
                dict(recipe=dict(task_type='comparison',axis=[],common={},variants=[{},{}])),
                dict(name='\0abc'),dict(schema_version=True),dict(pins=[]),dict(recipe={'scheduled':1})]:
            r=client.post('/api/templates',json=dict(personal(),**fields))
            assert r.status_code==400,(fields,r.text)
        for data in ({'values':{'budget':{'max_frames':0}}},{'values':{'snrs':[None]}},
                     {'values':{'code_ids':[]}}, {'values':{'waveform_parameters':{'modulation':'xxx'}}}):
            r=client.post('/api/templates/'+key+'/create',json=data)
            assert r.status_code==400,r.text
        assert len(app.state.store.sequences())==0

def test_loopback_previews_both_domains_without_publishing(tmp_path):
    store=Store(tmp_path)
    body=dict(revision=1,start=False)
    proposal=templates.launch(store,'waveform-loopback',body,preview=True)
    request=proposal['sample_request']
    assert request['experiment']['plan_hash']!=proposal['plan_hash'] and 'variant' not in request
    c,cfg,data=experiments.trace(store,dict(request,frames=8))
    iq=experiments.summary_trace(c,cfg,data)
    bits=experiments.bit_summary(c,cfg,data)
    assert bits['bit_total']==1000 and bits['source']==bits['bits']
    assert not bits['encoded'] and not bits['all_zero'] and not bits['bit_errors']
    assert iq['geometry']['samples']==36 and iq['geometry']['pad_bits']==3
    assert iq['channel']=='iq_loopback' and iq['noise_variance']==0 and iq['waveform']=='ofdm'
    assert not store.codes() and not store.sequences()
    with pytest.raises(ValueError,match='对比实验'):
        experiments.trace(store,dict(request,variant=0))
    with pytest.raises(ValueError):
        templates.launch(store,'waveform-loopback',{'values':{'snrs':[2]}},preview=False)
    edited=deepcopy(request)
    edited['experiment']['config']['source_bits']=127
    with pytest.raises(ValueError,match='重新预览'):
        experiments.trace(store,edited)
    seq=templates.launch(store,'waveform-loopback',dict(body,plan_hash=proposal['plan_hash']),preview=False)
    [task]=store.get_sequence(seq['id'])['tasks']
    assert experiments.summary_trace(*experiments.trace(store,dict(task_id=task['id'],frames=8)))==iq
    with pytest.raises(ValueError,match='另选方案'):
        experiments.trace(store,dict(task_id=task['id'],variant=1))


def test_comparison_samples_use_each_actual_arm_without_moving_baseline(tmp_path):
    store=Store(tmp_path)
    item=definition(templates.catalog()['waveforms'])
    item['recipe']['baseline']=1
    template=templates.save(store,item)
    body=dict(revision=1,start=False)
    proposal=templates.launch(store,template['id'],body,preview=True)
    request=proposal['sample_request']
    assert request['variant']==1
    assert type(request['experiment']['common']['snrs'][1]) is int
    def preview(**options):
        return experiments.summary_trace(*experiments.trace(store,dict(frames=2,**options)))
    results=[preview(experiment=request['experiment'],variant=i) for i in range(3)]
    assert [s['waveform'] for s in results]==['ofdm','otfs','afdm']
    assert results[1]==preview(experiment=request['experiment'])==preview(**request)
    for invalid in (-1,3,16,None,True,1.8):
        with pytest.raises(ValueError,match='variant'):
            preview(experiment=request['experiment'],variant=invalid)
    changed=deepcopy(request)
    changed['experiment']['baseline']=2
    with pytest.raises(ValueError,match='重新预览'):
        preview(**changed)
    assert not store.codes() and not store.sequences()
    seq=templates.launch(store,template['id'],dict(body,plan_hash=proposal['plan_hash']),preview=False)
    assert seq['comparison']['baseline']==1
    tasks=store.get_sequence(seq['id'])['tasks']
    for i,result in enumerate(results):
        job=next(t for t in tasks if t['variant']==i and t['point_index']==0)
        assert result==preview(task_id=job['id'])
