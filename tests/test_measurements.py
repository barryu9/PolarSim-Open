"""All-zero statistics, admission speed and exact observation coverage."""
import csv
from io import StringIO
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import numpy as np
import pytest

from polar_sim import frame_archive as archive
from polar_sim import measurements
from polar_sim import programs
from polar_sim.backup_service import capture,pack,restore
from polar_sim.batch_gate import _rate_check
from polar_sim.decoder import run_chunk
from polar_sim.generator import generate
from polar_sim.model import normalize_config
from polar_sim.program_import import install
from polar_sim.results import task_statistics
from polar_sim.store import Store
from polar_sim.web import create_app
from test_accounts import post,setup

ROOT=Path(__file__).resolve().parents[1]
EXAMPLES=ROOT/'examples/programs'


@pytest.fixture
def registered(tmp_path,monkeypatch):
    location=tmp_path/'programs'
    monkeypatch.setenv('POLARSIM_PROGRAM_DIR',str(location))
    for p in EXAMPLES.glob('*/*/1.1.0/manifest.json'):
        report=install(p.parent,verify_in_process=True)
        assert set(report['checks'])>={'visualization','performance','batch_prefix','typed_outputs'}
        perf=report['performance']
        assert perf['measured_per_second']>=perf['required_per_second']
    return location


def config():
    return dict(snrs=[0],list_size=1,channel=dict(model='bsc_demo',version='1.1.0',parameters=dict(p=.2)),
                decoder='sum_demo',decoder_version='1.1.0',decoder_parameters={'weights':[1.]},
                seed=55,adaptive=False,max_frames=39,batch_size=5,chunk_size=17,timing=dict(warmup=1,repeats=3))


def design():
    return generate(dict(design='repeat_demo',design_version='1.1.0'))


def run(store):
    code=store.import_codes(design())[0]
    sid=store.create_sequence('Statistics')['id']
    [job]=store.create_batch(sid,[code['code_hash']],[1],config(),start=False)
    cfg=job['config']
    for i,n in enumerate([17,17,5]):
        result=run_chunk(job['id'],code,cfg,0,i,n,i*17)
        store.commit(job,result)
        assert '_observations' not in result
    return store.status(job['id'],'completed')


def test_api_coverage_and_csv(registered,tmp_path):
    app=create_app(tmp_path/'data',start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        store=app.state.store
        job=run(store)
        route='tasks/'+job['id']+'/statistics'
        meta=client.get('/api/'+route).json()
        assert meta['task_type']=='statistics'
        values=meta['points'][0]['metrics']
        assert values['design.distance']['value']==9
        assert 0<values['channel.flips']['value']<3
        assert 0<values['channel.clean']['value']<39
        assert values['decoder.margin']['value']>0
        assert values['decode_calls']['value']==27
        assert values['decoder.time_us']['value']>0 and values['decoder.time_us']['frames']==39
        assert values['channel.time_us']['value']>0
        assert values['FER']==values['BER'] and 'scl_frames' not in values
        labels=[f['key'] for f in client.get('/api/statistics').json()['fields']]
        assert {'scl_pruned','scl_crc_empty_list','BER','FER'}<=set(labels)
        for href in [route,'sequences/'+job['sequence_id']+'/statistics']:
            response=client.get('/api/'+href+'.csv')
            assert response.is_success
            rows=list(csv.DictReader(StringIO(response.content.decode('utf-8-sig'))))
            assert {r['metric'] for r in rows}==set(values)
        for kind,form in [('channel','html'),('decoder','groups'),('design','groups')]:
            preview=post(client,'programs/preview',kind=kind,task_id=job['id'])
            assert preview['visualization']['type']==form


@pytest.mark.parametrize('mode',['statistics','compressed'])
def test_measured_archive_and_backup(registered,tmp_path,mode):
    store=Store(tmp_path/'data')
    job=run(store)
    expected=task_statistics(job)['points']
    assert store.audit_task(job['id'],'full')['chunks']==3
    archived=archive.archive_task(store,job['id'],mode)
    assert task_statistics(archived)['points']==expected
    restored=Store(store.root)
    assert not restored.file_errors
    snap=capture(restored,[job['sequence_id']])[0]
    twin=restore(restored,pack(restored,snap))['restored'][0]['tasks'][0]
    for key in (job['id'],twin['id']):
        rebuilt=archive.restore_task(restored,key)
        assert task_statistics(rebuilt)['points']==expected
        assert restored.audit_task(key,'full')['chunks']==3
        assert task_statistics(restored.get_task(key))['points']==expected


def test_exact_prefix_and_missing_coverage(registered):
    code=design()
    cfg=normalize_config(config(),[code])
    result=run_chunk('a',code,cfg,0,0,17,0)
    expected=result['_observations'].arrays['decoder.margin'][:8].copy()
    result['frames']=8
    measurements.finalize(result)
    assert result['measurements']['timing']['n']==5
    margin=result['measurements']['decoder.margin']
    assert margin['n']==8 and margin['total']==expected.sum()
    measurements.validate(result,cfg)
    margin['n']=9
    with pytest.raises(ValueError):measurements.validate(result,cfg)


def test_optional_native_timing_and_old_diagnostics(tmp_path):
    code=generate(dict(N=32,payload=16))
    cfg=dict(list_size=2,seed='9223372036854775807',snrs=[0],adaptive=False,max_frames=17,chunk_size=17,batch_size=5)
    direct=run_chunk('base',code,normalize_config(cfg,[code]),0,0,17)
    assert '_observations' not in direct
    store=Store(tmp_path)
    store.import_codes(code)
    seq=store.create_sequence('native')
    [job]=store.create_batch(seq['id'],[code['code_hash']],[2],dict(cfg,timing=True),start=False)
    result=run_chunk(job['id'],code,job['config'],0,0,17)
    for key in ('packed','packed_bit_errors','scl_records'):
        assert direct[key].tobytes()==result[key].tobytes()
    store.commit(job,result)
    active=store.get_task(job['id'])
    fields=task_statistics(active)['points'][0]['metrics']
    assert fields['scl_frames']['value']==17 and fields['decode_calls']['value']==4
    del active['points'][0]['BER']
    del active['points'][0]['scl_frames']
    legacy=task_statistics(active)['points'][0]['metrics']
    assert legacy['BER']['value'] is None and not legacy['scl_frames']['complete']


def test_gate_and_declarative_values(monkeypatch):
    with pytest.raises(ValueError,match='未达标'):_rate_check('decoder',10000,10,32)
    with pytest.raises(ValueError,match='未达标'):_rate_check('channel',1e6,79000,128)
    monkeypatch.setenv('POLARSIM_MIN_CHANNEL_RATIO','0.50')
    with pytest.raises(ValueError):_rate_check('channel',100000,12000,32)
    for fields in [[dict(key='n',type='string')],[dict(key='x',reduce='bad')],[dict(key='rate')],[dict(key='x')]*2]:
        with pytest.raises(ValueError):measurements.descriptors('decoder',fields)
    schema=measurements.descriptors('channel',[dict(key='flips',type='integer')])
    for data in [{},{'flips':[.2,.5]},{'flips':[1,2,3]},{'flips':[1,np.inf]}]:
        with pytest.raises(ValueError):measurements.validate_values('channel',schema,data,2)
    fields=[dict(key='weights',type='number_array',default=[1],max_length=2,min=1,max=2),
            dict(key='caption',type='text',max_length=30,default='a')]
    programs.validate_fields(fields)
    obj=dict(parameters=fields)
    assert programs.parameters(obj,{'weights':[1,1.5]})['weights']==[1.,1.5]
    for bad in [[2,3],[1,2,2],None,[],[True]]:
        with pytest.raises(ValueError):programs.parameters(obj,dict(weights=bad))
    for bad in [-2,{'warmup':11},{'repeats':False},{'repeats':0},'true']:
        with pytest.raises(ValueError):measurements.timing_options(bad)


def test_bad_stream_never_published(tmp_path,monkeypatch):
    monkeypatch.setenv('POLARSIM_PROGRAM_DIR',str(tmp_path/'installed'))
    draft=tmp_path/'draft'
    shutil.copytree(EXAMPLES/'channel/bsc_demo/1.1.0',draft)
    file=draft/'program.py'
    file.write_text(file.read_text('utf-8').replace('flips=flips,','flips=flips+len(flips),'),'utf-8')
    with pytest.raises(ValueError,match='前缀'):install(draft,verify_in_process=True)
    assert not (tmp_path/'installed/channel/bsc_demo/1.1.0').exists()
