"""Names and experiment annotations stay out of frozen numerical identities."""
import csv
import io
import json
from fastapi.testclient import TestClient
import pytest

from polar_sim.naming import format_name
from polar_sim.web import create_app
from test_accounts import setup, post, login, PASSWORD


@pytest.fixture
def api(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        yield client,app.state.store


def plan(client,seed='9223372036854775807',name=''):
    seq=post(client,'sequences',name=name,auto_name=not name,note='link budget')
    codes=client.get('/api/codes').json()
    code=codes[0] if codes else post(client,'codes/generate',N=16,payload=8,save=True,note='link layer')
    cfg=dict(snrs=[0,1],seed=seed,chunk_size=8,batch_size=8,max_frames=32,min_frames=8)
    url='sequences/'+seq['id']+'/tasks/'
    data=dict(config=cfg,code_ids=[code['code_hash']],list_sizes=[2,4],note='east site',start=False)
    preview=post(client,url+'preview',**data)
    jobs=post(client,url+'batch',**data)
    assert [i['name'] for i in jobs]==[i['name'] for i in preview['tasks']]
    return seq,code,jobs


def test_naming_rules_and_annotations(api):
    client,store=api
    rules=dict(sequence='Study {date}',code='{family}-{method}-{N}x{K}',task='Test {snr}/{channel}/{index}')
    assert post(client,'naming',rules=rules)['rules']=={}
    assert post(client,'naming',rules=rules,save=True)['rules']==rules
    seq,code,jobs=plan(client)
    assert seq['name'].startswith('Study ') and code['name']=='POLAR-pw-16x8'
    assert jobs[0]['name']=='Test 0/AWGN/1' and jobs[-1]['name']=='Test 1/AWGN/4'
    assert post(client,'codes/generate',N=16,payload=8,name='explicit')['name']=='explicit'
    job=jobs[0]
    sid,tid=seq['id'],job['id']
    digest=job['document']['sampling_hash']
    assert post(client,'codes/'+code['code_hash']+'/note',note='new draft')['code_hash']==code['code_hash']
    assert post(client,'tasks/'+tid+'/note',note=' pass one ')['note']=='pass one'
    post(client,'sequences/'+sid+'/update',note='flight')
    store.reload(True)
    task=store.get_task(tid)
    assert task['document']['sampling_hash']==digest
    assert task['codes'][0]['metadata']['note']=='link layer'
    assert store.codes()[0]['metadata']['note']=='new draft'
    item=next(csv.DictReader(io.StringIO(store.csv_bytes([task]).decode('utf-8-sig'))))
    assert [item[k+'_note'] for k in ['sequence','task','code']]==['flight','pass one','link layer']
    for note in [None,'a'*101,42,'\nabc']:
        assert client.post('/api/tasks/'+tid+'/note',json=dict(note=note)).status_code==400
    assert post(client,'naming',rules={},save=True)['rules']=={}


def test_bad_patterns_and_truncation(api):
    client,_=api
    for pattern in ['{x}', '{code.__class__}', '{{N}}','test','N={N}\n','{N}'*60,3,[]]:
        assert client.post('/api/naming',json=dict(rules={'code':pattern},save=True)).status_code==400
    assert client.get('/api/naming').json()['rules']=={}
    assert len(format_name('task','{code} {N}',{'code':'long'*120}))<=160


def test_seed_index_and_stream_matching(api):
    client,store=api
    a,code,jobs=plan(client,name='Polar A')
    key=jobs[0]['config']['seed']
    plan(client,seed='72',name='Polar B')
    url='seeds/'+key+'/preference'
    post(client,url,note='calibration',starred=True)
    assert client.get('/api/seeds',params=dict(starred=True)).json()['total']==1
    items=client.get('/api/seeds',params=dict(q='Calibration  L=4  ＡＷＧＮ  EAST')).json()['items']
    assert len(items)==1 and items[0]['seed']==key and items[0]['current_tasks']==4
    assert client.get('/api/seeds?order=seed').json()['items'][0]['seed']==key
    post(client,url,starred=False)
    assert client.get('/api/seeds?order=seed').json()['items'][0]['seed']=='72'
    baseline=jobs[0]['id']
    linked=client.get('/api/pairing/tasks',params=dict(limit=10,baseline=baseline,compatible=True)).json()
    assert linked['total']==1 and linked['items'][0]['list_size']==4
    assert linked['items'][0]['seed']==key and linked['items'][0]['compatible']
    all_jobs=client.get('/api/pairing/tasks').json()
    assert len(all_jobs)==8
    paged=client.get('/api/pairing/tasks',params=dict(limit=2,baseline=baseline,seed=72,q='L=2')).json()
    assert paged['total']==2 and all('seed' in t['differences'] for t in paged['items'])
    assert client.get('/api/pairing/tasks?compatible=true').status_code==400
    assert client.post('/api/'+url,json=dict(starred=1)).status_code==400
    assert client.post('/api/seeds/3/preference',json=dict(starred=True)).status_code==404
    prefs=json.loads((store.root/'seeds.json').read_bytes())
    assert prefs['seeds'][key]['note']=='calibration'


def test_scoped_search_and_preferences(api):
    client,_=api
    seq,c,jobs=plan(client)
    post(client,'naming',rules=dict(code='foo-{N}'),save=True)
    email='other@example.test'
    post(client,'admin/accounts',email=email,group='researcher',password=PASSWORD)
    login(client,email)
    assert client.get('/api/naming').json()['rules']=={}
    assert client.get('/api/seeds').json()['total']==0
    assert client.get('/api/pairing/tasks').json()==[]
    assert client.get('/api/pairing/tasks?baseline='+jobs[0]['id']).status_code==404
    assert client.post('/api/codes/'+c['code_hash']+'/note',json=dict(note='x')).status_code==404
    assert client.post('/api/tasks/'+jobs[0]['id']+'/note',json=dict(note='x')).status_code==404
