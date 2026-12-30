"""Acceptance checks for scoped comparison, durable seeds and bounded journals."""
import json
import re
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from polar_sim.journal import MAX_SCAN_BYTES, read_page
from polar_sim.store import Store
from polar_sim.web import create_app, export_filename


def setup(store, name='测试序列', seed='9223372036854775807', snrs=None):
    codes=store.codes()
    code=next((c for c in codes if c['N']==16),None)
    if not code:code=store.import_codes(dict(N=16,payload=8,profile=list(range(8,16)),name='小码'))[0]
    seq=store.create_sequence(name)
    jobs=store.create_batch(seq['id'],[code['code_hash']],[2,4],dict(snrs=snrs or [0,1],seed=seed,
        min_frames=8,max_frames=16,extended_max_frames=16,auto_extend=False,chunk_size=8,batch_size=8),start=False)
    return seq,jobs


@pytest.fixture
def api(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    app.state.auth.setup(app.state.auth.bootstrap,'workspace-test-password')
    with TestClient(app) as client:
        r=client.post('/api/auth/login',json={'password':'workspace-test-password'})
        client.headers['x-csrf-token']=r.json()['csrf']
        yield client,app.state.store


def test_mutually_exclusive_snr_and_range_batch(tmp_path):
    store=Store(tmp_path)
    c=store.import_codes(dict(N=16,payload=8,profile=list(range(8,16))))[0]
    seq=store.create_sequence('范围实验')
    base=dict(snr_start=0,snr_stop=1,snr_step=.25,min_frames=1,max_frames=8,extended_max_frames=8)
    with pytest.raises(ValueError,match='二选一'):
        store.create_batch(seq['id'],[c['code_hash']],[2],dict(base,snrs=[0]),start=False)
    tasks=store.create_batch(seq['id'],[c['code_hash']],[2],base,start=False)
    assert [t['config']['snrs'][0] for t in tasks]==[0,.25,.5,.75,1]
    assert all(not any(k in t['document']['config'] for k in ('snr_start','snr_stop','snr_step')) for t in tasks)


def test_seed_registry_exact_reuse_persistence_search_and_delete(tmp_path):
    store=Store(tmp_path);seq,jobs=setup(store)
    seeds=store.seeds('9223372036854775807')
    assert seeds['items'][0]['seed']=='9223372036854775807' and seeds['items'][0]['uses']==4
    setup(store,'另一个实验')
    assert store.seeds()['total']==1 and store.seeds()['items'][0]['uses']==8
    store.delete('sequence',seq['id'])
    recovered=Store(tmp_path)
    assert recovered.seeds('另一个')['items'][0]['seed']=='9223372036854775807'
    assert json.loads((tmp_path/'seeds.json').read_text(encoding='utf-8'))['seeds']['9223372036854775807']['uses']==8


def test_generated_seed_not_registered_until_task_creation(api):
    client,store=api
    for mode in ('random','time'):
        r=client.post('/api/seeds/generate',json={'mode':mode});assert r.status_code==200
        seed=r.json()['seed'];assert isinstance(seed,str) and 0<=int(seed)<2**63
    assert client.get('/api/seeds').json()['total']==0
    assert client.post('/api/seeds/generate',json={'mode':'wrong'}).status_code==400
    seq,jobs=setup(store,seed=seed)
    assert client.get('/api/seeds',params={'q':seed}).json()['items'][0]['seed']==seed


def test_scoped_curves_and_validation(api):
    client,store=api
    seq1,_=setup(store,'第一组');seq2,_=setup(store,'第二组');seq3,_=setup(store,'第三组')
    assert client.get('/api/plot-curves').json()==[]
    r=client.get('/api/plot-curves',params={'sequences':seq1['id']+','+seq2['id']})
    assert r.status_code==200
    values=r.json();assert len(values)==4 and {c['sequence_id'] for c in values}=={seq1['id'],seq2['id']}
    assert all(c['N']==16 and c['payload']==8 and len(c['points'])==2 for c in values)
    assert client.get('/api/plot-curves',params={'sequences':seq1['id']+','+seq1['id']}).status_code==400
    assert client.get('/api/plot-curves',params={'sequences':'bad'}).status_code==404


def test_chinese_download_names_for_sequence_and_selection(api):
    client,store=api;seq,jobs=setup(store,'比较实验:中文/名称')
    expected=export_filename(seq['name'],seq['id'],'csv')
    assert seq['id'].split('_')[-1] in expected and ':' not in expected and '/' not in expected
    r=client.get('/api/sequences/'+seq['id']+'/csv')
    assert unquote(re.search(r"filename\*=utf-8''([^;]+)",r.headers['content-disposition'],re.I)[1])==expected
    r=client.get('/api/sequences/'+seq['id']+'/export?scope=results')
    assert unquote(re.search(r"filename\*=utf-8''([^;]+)",r.headers['content-disposition'],re.I)[1])==export_filename(seq['name'],seq['id'],'zip','results')
    for ext in ('csv','zip'):
        r=client.post('/api/sequences/'+seq['id']+'/export-selected',json={'task_ids':[t['id'] for t in jobs],'format':ext})
        assert r.status_code==200 and seq['id'].split('_')[-1] in unquote(r.headers['content-disposition'])
        assert 'polar-export.'+ext in r.headers['content-disposition']


def test_isolated_journal_levels_context_dedup_and_deleted_task(tmp_path,monkeypatch):
    store=Store(tmp_path);seq,jobs=setup(store);other,_=setup(store,'另一个')
    store.event(jobs[0]['id'],'failed','译码失败')
    store.event(jobs[0]['id'],'failed','译码失败')
    store.event(jobs[1]['id'],'frame_cap','预算结束')
    store.event(other['id'],'sequence_edited','其他序列设置')
    error=store.events(seq['id'],level='error')['items']
    assert len(error)==1 and error[0]['sequence_name']==seq['name'] and error[0]['sampling']['seed']=='9223372036854775807'
    assert len(store.events(seq['id'],level='warning')['items'])==1
    store.delete('task',jobs[0]['id'])
    deleted=store.events(seq['id'],query='二次确认')['items'][0]
    assert deleted['task_id']==jobs[0]['id'] and deleted['sequence_id']==seq['id']
    def expensive(*args,**kwargs):raise AssertionError('Log read hydrated all task documents')
    monkeypatch.setattr(store,'get_task',expensive);monkeypatch.setattr(store,'get_sequence',expensive)
    assert store.events(seq['id'])['items']
    assert {e['sequence_id'] for e in store.events()['items']}=={seq['id'],other['id']}


def test_journal_paging_stable_under_append_and_malformed_lines(tmp_path):
    p=tmp_path/'events.jsonl'
    p.write_text('null\nnot-json\n'+''.join(json.dumps(dict(id=str(i),level='info',category='task',message='事件'))+'\n' for i in range(76)),encoding='utf-8')
    first=read_page(p,limit=25);assert [e['id'] for e in first['items']]==[str(i) for i in range(75,50,-1)]
    with p.open('a',encoding='utf-8') as f:f.write(json.dumps(dict(id='new',level='warning',category='task'))+'\n')
    values=first['items'];page=first
    while page['has_more']:
        page=read_page(p,cursor=page['next_cursor'],limit=25);values+=page['items']
    assert [e['id'] for e in values]==[str(i) for i in range(75,-1,-1)]
    assert read_page(p)['items'][0]['id']=='new'


def test_filtered_journal_byte_scan_is_bounded(tmp_path):
    p=tmp_path/'big.jsonl';line=json.dumps(dict(level='info',category='task',message='x'*3500))+'\n'
    p.write_text(''.join(json.dumps(dict(id=str(i),level='info',category='task',message='x'*3500))+'\n' for i in range(450)),encoding='utf-8')
    page=read_page(p,level='error')
    assert page['items']==[] and page['has_more'] and page['scanned_bytes']<=MAX_SCAN_BYTES
    values=[];cursor=None
    while True:
        batch=read_page(p,cursor=cursor,limit=100);values += [v['id'] for v in batch['items']]
        assert batch['scanned_bytes']<=MAX_SCAN_BYTES
        if not batch['has_more']:break
        cursor=batch['next_cursor']
    assert values==[str(i) for i in range(449,-1,-1)]
    with pytest.raises(ValueError):read_page(p,level='invalid')
    with pytest.raises(ValueError):read_page(p,cursor=-1)


def test_sequence_log_route_and_api_pagination(api):
    client,store=api;seq,_=setup(store)
    for i in range(60):store.event(seq['id'],'progress',f'日志 {i}')
    page=client.get('/api/sequences/'+seq['id']+'/events',params={'limit':25,'category':'progress'}).json()
    assert len(page['items'])==25 and page['has_more']
    assert client.get('/sequences/'+seq['id']+'/logs').status_code==200
    assert client.get('/workspace.js').status_code==200
    assert client.get('/api/system').json()['log_error'] is None
