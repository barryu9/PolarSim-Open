"""Versioned registration must never rewrite a pinned runtime or choose a fallback."""
from concurrent.futures import ThreadPoolExecutor
import json
import shutil

import numpy as np
import pytest
from fastapi.testclient import TestClient

from polar_sim.decoder import run_chunk
from polar_sim.file_store import Store
from polar_sim.program_import import install
from polar_sim.programs import catalog,resolve
from polar_sim.web import create_app
from test_accounts import setup,login,create,post
from test_programs import ROOT,package,repetition,options

EXAMPLES=ROOT/'examples/programs'
ROLES=('channel/bsc_demo','design/repeat_demo','decoder/sum_demo','waveform/bpsk_iq_demo')
REMOVE='programs/uninstall'


@pytest.fixture
def api(tmp_path,monkeypatch):
    monkeypatch.setenv('POLARSIM_PROGRAM_DIR',str(tmp_path/'programs'))
    app=create_app(tmp_path/'data',start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        yield app.state.store,client


def example(role,version='1.0.0'):
    return EXAMPLES/role/version


def add(role,version='1.0.0',**kw):
    return install(example(role,version),verify_in_process=True,**kw)


def pick(client,role,version='1.0.0'):
    key=role+'/'+version
    p=next(x for x in client.get('/api/programs').json()['items'] if x['key']==key)
    return {i:p[i] for i in ('kind','id','version','sha256')}


def remove(client,ref):
    preview=post(client,REMOVE+'/preview',**ref)
    return post(client,REMOVE,token=preview['token'],confirm=preview['program'],**ref)


def denied(client,url,body,status=400):
    response=client.post('/api/'+url,json=body)
    assert response.status_code==status,response.text
    return response.json()['error']


def test_every_builtin_is_protected(api):
    store,client=api
    entries=client.get('/api/programs').json()['items']
    assert {x['kind'] for x in entries}=={'channel','decoder','waveform','design'}
    for item in entries:
        assert item['builtin']
        for url in (REMOVE+'/preview',REMOVE):
            assert '内置' in denied(client,url,item)
    assert client.get('/api/programs').json()['items']==entries


@pytest.mark.parametrize('role',ROLES)
def test_retire_and_verified_reinstall(api,tmp_path,role):
    _,client=api
    first=add(role)
    key=first['program']
    ref=pick(client,role)
    folder=tmp_path/'programs'/key
    before={p:p.read_bytes() for p in folder.glob('*') if p.is_file()}
    assert '指纹' in denied(client,REMOVE+'/preview',dict(ref,sha256='0'*64))
    denied(client,REMOVE,dict(ref,confirm=key))
    stale=post(client,REMOVE+'/preview',**ref)
    result=remove(client,ref)
    assert not result['installed'] and result['retains_runtime']
    assert not any(p['id']==ref['id'] for p in catalog()[0])
    assert not catalog()[1]
    assert resolve(*key.split('/'))['sha256']==ref['sha256']
    denied(client,'programs/availability',dict(ref,enabled=True))
    denied(client,'programs/preference',dict(ref,favorite=True))
    changed=tmp_path/'edited'
    shutil.copytree(example(role),changed)
    (changed/'README.en.md').write_text('other','utf-8')
    with pytest.raises(ValueError,match='原始文件'):
        install(changed,verify_in_process=True)
    assert client.post('/api/programs/import',content=package(example(role))).json()['operation']=='reinstall'
    assert add(role)['operation']=='reinstall'
    assert all(p.read_bytes()==b for p,b in before.items())
    assert pick(client,role)==ref
    assert '失效' in denied(client,REMOVE,dict(ref,token=stale['token'],confirm=key))


def test_confirmations_are_session_bound_and_require_authority(api):
    _,client=api
    role=ROLES[0]
    add(role)
    ref=pick(client,role)
    target=post(client,REMOVE+'/preview',**ref)
    data=dict(ref,token=target['token'],confirm=target['program'])
    post(client,'admin/groups/engineers',can_import=True,can_run=True,priority=1)
    member=create(client,'member')
    operator=create(client,'ops',group='engineers')
    login(client,member['email'])
    denied(client,REMOVE+'/preview',ref,403)
    denied(client,REMOVE,data,403)
    login(client,operator['email'])
    denied(client,REMOVE,data)
    assert not remove(client,ref)['installed']


def test_update_is_strict_forward_and_side_by_side(api):
    _,client=api
    role=ROLES[0]
    prior=add(role)
    ref=pick(client,role)
    params=dict(previous_key=prior['program'],previous_sha256=prior['sha256'])
    data=package(example(role,'1.1.0'))
    def send(blob=data,**kw):
        return client.post('/api/programs/import',content=blob,params={**params,**kw})
    assert send(package(example(ROLES[1],'1.1.0'))).status_code==400
    assert send(previous_sha256='bad').status_code==400
    assert send(package(example(role))).status_code==400
    from_web=send().json()
    assert from_web['operation']=='update' and from_web['status']=='awaiting_local_test'
    assert pick(client,role)==ref
    assert add(role,'1.1.0',**params)['operation']=='update'
    new=pick(client,role,'1.1.0')
    assert ref['sha256']!=new['sha256']
    assert send().status_code==400
    remove(client,ref)
    assert pick(client,role,'1.1.0')==new
    assert send().status_code==400


def test_existing_tasks_run_after_uninstall_in_fresh_store(api):
    store,client=api
    for role in ROLES[:3]:add(role)
    code=repetition()
    store.import_codes(code)
    seq=store.create_sequence('Version pin')
    [t]=store.create_batch(seq['id'],[code['code_hash']],[1],options(),start=False)
    original=run_chunk(t['id'],code,t['config'],0,0,256,0)
    for role in ROLES[:3]:remove(client,pick(client,role))
    with pytest.raises(ValueError,match='卸载'):
        store.create_batch(seq['id'],[code['code_hash']],[1],dict(options(),snrs=[1]),start=False)
    assert '卸载' in denied(client,'codes/generate',dict(design='repeat_demo',design_version='1.0.0'))
    assert '卸载' in denied(client,'experiments/preview',dict(code_ids=[code['code_hash']],
        config=dict(waveform=dict(model='ofdm'),snrs=[1],decoder='hard_bits',batch_size=4)))
    fresh=Store(store.root)
    again=fresh.get_task(t['id'])
    assert t['document']['sampling_hash']==again['document']['sampling_hash']
    rerun=run_chunk(t['id'],again['codes'][0],again['config'],0,0,256,0)
    np.testing.assert_array_equal(original['packed_bit_errors'],rerun['packed_bit_errors'])
    fresh.commit(again,rerun)
    assert fresh.audit_task(t['id'])['chunks']==1


def test_block_unregistered_waveform_in_comparisons_and_templates(api):
    _,client=api
    role=ROLES[-1]
    add(role)
    w=dict(model='bpsk_iq_demo',version='1.0.0')
    config=dict(source_bits=16,waveform=w,batch_size=8,snrs=[1])
    tpl=post(client,'templates',recipe=dict(config=config),name='Saved')
    remove(client,pick(client,role))
    for url,req in (
        ('experiments',dict(config=config)),('experiments/preview',dict(config=config)),
        ('signals/trace',dict(experiment=dict(config=config))),
        ('templates',dict(recipe=dict(config=config),name='new')),
        ('templates/'+tpl['id']+'/preview',dict(revision=tpl['revision'])),
        ('comparisons/preview',dict(axis='waveform',common=dict(source_bits=16),
                 variants=[dict(waveform=w),dict(waveform=dict(model='ofdm'))]))):
        assert '卸载' in denied(client,url,req),url


def test_revoked_local_approval_and_conflicting_reinstall(api):
    _,client=api
    role=ROLES[0]
    add(role)
    remove(client,pick(client,role))
    calls=[]
    def authorize():
        if calls:raise PermissionError('revoked')
        calls.append(1)
    with pytest.raises(PermissionError):
        add(role,authorize=authorize)
    assert all(x['builtin'] for x in catalog()[0])
    def publish(_):
        try:
            return install(example(role))['operation']
        except ValueError as exc:
            assert '已存在' in str(exc) or '状态已改变' in str(exc)
            return 'conflict'
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(publish,[0,1]))==['conflict','reinstall']
    assert pick(client,role)


def test_damaged_registration_is_not_silently_enabled(api,tmp_path):
    _,client=api
    add(ROLES[0])
    ref=pick(client,ROLES[0])
    state=remove(client,ref)
    (tmp_path/'programs'/state['program']/'registration.json').write_text(
        json.dumps(dict(state,sha256='0'*64)),'utf-8')
    items,errors=catalog()
    assert len(errors)==1 and all(i['builtin'] for i in items)
    assert resolve(ref['kind'],ref['id'],ref['version'])['sha256']==ref['sha256']
