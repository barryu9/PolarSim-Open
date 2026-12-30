"""Multi-user authorization at API, storage, job and scheduler boundaries."""
from collections import Counter
from concurrent.futures import Future
import hashlib
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from polar_sim.access import principal
from polar_sim.accounts import Auth, local_importer, profile
from polar_sim.backup_service import capture, pack
from polar_sim.decoder import run_chunk
from polar_sim.engine import Engine
from polar_sim.store import Store
from polar_sim.web import create_app
from test_dev_core import small_code, commit

PASSWORD = 'multi-user-test-only-42'
ADMIN = 'admin@example.test'


def login(client, email=ADMIN, password=PASSWORD):
    response=client.post('/api/auth/login',json=dict(email=email,password=password))
    assert response.is_success,response.text
    client.headers['X-CSRF-Token']=response.json()['csrf']
    return client.get('/api/auth/status').json()['user']


def post(client, url, **data):
    response=client.post('/api/'+url, json=data)
    assert response.is_success,response.text
    return response.json()


def setup(app, client):
    post(client,'auth/setup',email=ADMIN,token=app.state.auth.bootstrap,password=PASSWORD)
    return login(client)


def create(client, name, group='researcher', **kw):
    return post(client,'admin/accounts',email=name+'@example.test',group=group,password=PASSWORD,**kw)


def task(client, name, start=False, seed=888, count=2):
    code = post(client,'codes/generate',N=32,payload=16,family='polar',method='5g',save=True,name=name+' code')
    seq = post(client,'sequences',name=name)
    response=post(client,'sequences/'+seq['id']+'/tasks/batch',code_ids=[code['code_hash']],list_sizes=[4],
                  config=dict(snrs=list(range(count)),seed=seed,adaptive=False,max_frames=64,
                              chunk_size=8,batch_size=4),start=start)
    return seq['id'], response[0]['id'], code


def test_email_migration_registration_groups_and_admin_boundary(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        me=setup(app,client)
        assert me['admin'] and me['can_import']
        assert client.post('/api/auth/login',json=dict(password=PASSWORD)).status_code==403
        other=create(client,'other','admin')
        for user in (me,other):
            assert client.post('/api/admin/accounts/'+user['id'],json=dict(disabled=True)).status_code==403
        assert client.post('/api/auth/register',json=dict(email='b@test.dev',password=PASSWORD)).status_code==403
        post(client,'admin/policy',registration=True,show_activity=False)
        assert client.get('/api/system').json()['activity'] is None
        assert client.post('/api/admin/groups/researcher',json=dict(priority=1,can_run=True,can_import=True)).status_code==400
        for email in ('invalid@','a..bad@test.dev','admin@example.test','a@xyz'):
            assert client.post('/api/auth/register',json=dict(email=email,password=PASSWORD)).status_code==400
        assert client.post('/api/auth/register',json=dict(email='x@test.dev',password=PASSWORD,group='admin')).status_code==400
        post(client,'auth/register',email=' Member@Example.Test ',password=PASSWORD)
        admin=post(client,'admin/policy',registration=False)
        assert 'credential' not in json.dumps(admin)
        assert 'hash' not in json.dumps(admin)
        post(client,'admin/groups/engineers',can_run=True,priority=3,can_import=True)
        member=login(client,'member@example.test')
        assert not member['can_import'] and not member['admin']
        assert client.get('/api/admin/accounts').status_code==403
        assert client.post('/api/programs/import',content=b'bad').status_code==403
        with pytest.raises(PermissionError):
            local_importer(tmp_path,member['email'],PASSWORD)
        cookie=client.cookies.get('polar_session')
        login(client)
        post(client,'admin/accounts/'+member['id'],group='engineers',priority=6)
        result=client.get('/api/auth/status',headers={'Cookie':'polar_session='+cookie})
        assert not result.json()['authenticated']
        assert login(client,member['email'])['weight']==6
        assert client.post('/api/programs/import',content=b'bad').status_code==400
        check=local_importer(tmp_path,member['email'],PASSWORD)
        assert check()==member['id']
        login(client)
        post(client,'admin/groups/engineers',can_run=True,priority=3,can_import=False)
        with pytest.raises(PermissionError):
            check()
        post(client,'admin/accounts/'+member['id'],password='changed-password',disabled=True)
        assert client.post('/api/auth/login',json=dict(password='changed-password',email=member['email'])).status_code==403


def test_legacy_password_only_setup_and_bind_email(tmp_path):
    store=Store(tmp_path)
    salt=bytes(range(16))
    store.set_setting('auth',dict(salt=salt.hex(),hash=hashlib.pbkdf2_hmac('sha256',PASSWORD.encode(),salt,350000).hex()))
    old=store.create_sequence('Unowned history')
    path=store.sequence_dir(old['id'])/'sequence.json'
    raw=json.loads(path.read_bytes())
    raw.pop('owner_id')
    path.write_text(json.dumps(raw),encoding='utf8')
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        assert login(client,'')['admin']
        assert client.get('/api/sequences').json()[0]['id']==old['id']
        post(client,'auth/profile',email=ADMIN,current_password=PASSWORD)
        assert client.get('/api/system').status_code==401
        assert login(client)['id']=='local'
        assert not client.get('/api/auth/status').json()['legacy_login']
        assert 'owner_id' not in json.loads(path.read_bytes())


def test_private_workspaces_jobs_backups_and_shared_programs(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store
    with TestClient(app) as client:
        setup(app,client)
        first=create(client,'one')
        second=create(client,'two')
        sid0,id0,c0=task(client,'private-admin')
        all_programs=client.get('/api/programs').json()['items']
        login(client,first['email'])
        sid1,id1,c1=task(client,'private-first',seed=982341)
        assert c1['code_hash']==c0['code_hash']
        post(client,'plots',plot=dict(name='private-first'))
        commit(store,store.get_task(id1))
        archive=pack(store,capture(store,[sid1])[0])
        backup=post(client,'backups/jobs',sequence_ids=[sid1])
        assert len(client.get('/api/seeds').json()['items'])==1
        assert 'private-admin' not in client.get('/api/events').text
        assert client.get('/api/sequences/'+sid0).status_code==404
        login(client,second['email'])
        assert client.get('/api/programs').json()['items']==all_programs
        for url in ('sequences','tasks','codes','live/sequences','pairing/tasks','plots','backups/jobs'):
            assert client.get('/api/'+url).json()==[],url
        for url in ('events','seeds'):
            assert client.get('/api/'+url).json()['items']==[]
        for url in ('sequences/'+sid1,'sequences/'+sid1+'/events','sequences/'+sid1+'/export',
                    'tasks/'+id1,'tasks/'+id1+'/csv','tasks/'+id1+'/export','live/sequences/'+sid1,
                    'pairing/compare?a='+id1+'&b='+id0,'plot-curves?sequences='+sid1,
                    'backups/jobs/'+backup['id'],'backups/jobs/'+backup['id']+'/download'):
            response=client.get('/api/'+url)
            assert response.status_code in (400,404), (url,response.text[:100])
            assert 'private-first' not in response.text
        for url,body in [('sequences/'+sid1+'/resume',{}),('tasks/'+id1+'/resume',{}),
                         ('compactions/jobs',dict(sequence_ids=[sid1])),('backups/jobs',dict(sequence_ids=[sid1])),
                         ('delete-intents',dict(kind='sequence',id=sid1)),
                         ('tasks/'+id1+'/archive/preview',dict(action='compressed'))]:
            assert client.post('/api/'+url,json=body).status_code in (400,404)
        for url in ('resources','system/shutdown','programs/availability','updates/upload','verification/start','files/reload'):
            assert client.post('/api/'+url,json={}).status_code==403
        data=client.post('/api/backups/restore',content=archive.read_bytes(),headers={'Content-Type':'application/zip'})
        assert data.is_success,data.text
        new=data.json()['restored'][0]
        assert new['id']!=sid1 and new['owner_id']==second['id']
        assert client.get('/api/sequences/'+new['id']).is_success
        assert len(client.get('/api/codes').json())==1
        login(client,first['email'])
        assert client.get('/api/sequences/'+new['id']).status_code==404
        assert len(client.get('/api/backups/jobs').json())==1
        assert client.get('/api/tasks/'+id1).json()['total_frames']==8
        assert client.get('/api/plots').json()[0]['name']=='private-first'


def owned_tasks(store, auth, user, count):
    token=principal.set(profile(auth.state['users'][user],auth.state))
    try:
        code=store.import_codes(small_code())[0]
        result=[]
        for i in range(count):
            group=store.create_sequence('worker '+str(i))
            result.extend(store.create_batch(group['id'],[code['code_hash']],[4],
                dict(snrs=[0],adaptive=False,max_frames=1600,chunk_size=8,batch_size=4)))
        return result
    finally:
        principal.reset(token)


@pytest.mark.parametrize('policy',['balanced','legacy'])
def test_weighted_worker_time_independent_of_sequence_count(tmp_path, monkeypatch, policy):
    class Controlled:
        def submit(self,fn,*args):
            fut=Future()
            fut.work=(fn,args)
            return fut
    store=Store(tmp_path)
    auth=Auth(store)
    auth.setup(auth.bootstrap,PASSWORD,ADMIN)
    high=auth.create(dict(email='fast@test.dev',password=PASSWORD,priority=3))['id']
    low=auth.create(dict(email='slow@test.dev',password=PASSWORD,priority=1))['id']
    tasks=owned_tasks(store,auth,high,1)+owned_tasks(store,auth,low,4)
    engine=Engine(store)
    engine.set_resources(dict(mode='thread',workers=1,core_count=1,max_active_sequences=1,scheduling=policy))
    def configure():
        engine.pool=engine.pool or Controlled()
        engine.pool_settings=dict(engine.resources)
    monkeypatch.setattr(engine,'configure_pool',configure)
    store.verification.batch([t['id'] for t in tasks])
    counts=Counter()
    engine.tick()
    for _ in range(64):
        assert len(engine.pending)==1
        future=next(iter(engine.pending))
        fn,args=future.work
        identity=args[0]
        counts[identity]+=1
        future.set_result(dict(fn(*args),seconds=.01))
        engine.tick()
    assert 46<=counts[tasks[0]['id']]<=50
    assert min(counts[t['id']] for t in tasks)>0
    identity=next(iter(engine.pending.values()))[0]
    uid=store._seqs[store._rows[identity]['sequence_id']]['owner_id']
    before=store.get_task(identity)['total_frames']
    auth.edit(uid,dict(disabled=True))
    engine.pause_unauthorized()
    assert store.get_task(identity)['status']=='pausing'
    f=next(iter(engine.pending))
    f.set_result(f.work[0](*f.work[1]))
    engine.tick()
    assert store.get_task(identity)['status']=='paused'
    assert store.get_task(identity)['total_frames']==before+8


def test_real_two_users_shared_pool_and_activity_toggle(tmp_path,monkeypatch):
    from threading import Event
    gate=Event()
    def controlled(*args):
        gate.wait(4)
        return run_chunk(*args)
    monkeypatch.setattr('polar_sim.engine.run_chunk',controlled)
    app=create_app(tmp_path)
    with TestClient(app) as client:
        setup(app,client)
        other=create(client,'other')
        post(client,'resources',mode='thread',workers=2,core_count=1,max_active_sequences=2)
        sid0,_,_=task(client,'primary',count=1)
        login(client,other['email'])
        sid1,_,_=task(client,'secondary',count=1)
        store=app.state.store
        ids=[store.get_sequence(s)['tasks'][0]['id'] for s in (sid0,sid1)]
        # Publish both to the real scheduler on the same turn.
        with app.state.engine.lock:
            for key in ids:
                app.state.engine.resume(key)
        seen=[]
        for i in range(250):
            status=client.get('/api/system').json()
            assert ids[0] not in json.dumps(status)
            seen.append(status['activity']['users'])
            if seen[-1]==2:gate.set()
            if all(store.get_task(key)['status']=='completed' for key in ids):break
            time.sleep(.01)
        assert max(seen)==2
        for key in ids:
            assert store.get_task(key)['total_frames']==64
            assert store.audit_task(key,'full')['chunks']==8
        login(client)
        post(client,'admin/policy',show_activity=False)
        login(client,other['email'])
        assert client.get('/api/system').json()['activity'] is None


def test_local_import_requires_initialization_and_authorized_group(tmp_path):
    import os
    import sys
    import subprocess
    root=Path(__file__).resolve().parents[1]
    target=tmp_path/'programs'
    data=tmp_path/'data'
    email='third@example.test'
    def launch():
        result=subprocess.run([sys.executable,root/'launcher.py','--data',data,
                    '--program-import',root/'examples/programs/channel/bsc_demo/1.0.0'],
                    stdin=subprocess.DEVNULL,capture_output=True,timeout=90,
                    env=dict(os.environ,POLARSIM_PROGRAM_DIR=str(target),POLARSIM_IMPORT_EMAIL=email,
                             POLARSIM_IMPORT_PASSWORD=PASSWORD))
        assert PASSWORD not in (result.stderr+result.stdout).decode('utf8',errors='replace')
        return json.loads(result.stdout.decode('utf8').splitlines()[-1])
    assert not launch()['passed']
    store=Store(data)
    auth=Auth(store)
    auth.setup(auth.bootstrap,PASSWORD,ADMIN)
    auth.create(dict(email=email,password=PASSWORD,group='author'))
    assert not launch()['passed']
    assert not list(target.rglob('program.py'))
    auth.save_group('author',dict(priority=1,can_run=True,can_import=True))
    assert launch()['passed']
    assert (target/'channel/bsc_demo/1.0.0/compatibility.json').is_file()


def test_guest_and_live_removals_are_scoped(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        other=create(client,'other')
        guest=create(client,'guest','guest')
        sid,identity,_=task(client,'Hidden')
        login(client,guest['email'])
        assert client.post('/api/sequences',json=dict(name='guest')).status_code==403
        login(client,other['email'])
        sid2,_,_=task(client,'visible')
        url='/api/live/sequences/'+sid2
        client.get('/api/sequences')
        rev=client.get(url).json()['revision']
        app.state.store.delete('task',identity)
        client.get('/api/sequences')
        update=client.get(url+'?since='+str(rev))
        assert update.is_success and identity not in update.text
        assert sid not in update.text and update.json()['removed']==[]

@pytest.mark.parametrize('second_ready',[True,False])
def test_staggered_verification_leaves_a_bounded_opening_for_other_owner(tmp_path,monkeypatch,second_ready):
    class Pool:
        def submit(self,*args):
            return Future()
    store=Store(tmp_path)
    auth=Auth(store)
    auth.setup(auth.bootstrap,PASSWORD,ADMIN)
    users=[auth.create(dict(email=f'worker{num}@test.dev',password=PASSWORD))['id'] for num in (0,1)]
    tasks=[owned_tasks(store,auth,u,1)[0] for u in users]
    first,second=[t['id'] for t in tasks]
    engine=Engine(store)
    engine.set_resources(dict(mode='thread',workers=2,core_count=1,max_active_sequences=2))
    def configure():
        engine.pool=Pool()
        engine.pool_settings=dict(engine.resources)
    monkeypatch.setattr(engine,'configure_pool',configure)
    monkeypatch.setattr(engine,'audit_pool',Pool())
    store.verification.batch([first])
    engine.tick()
    assert [p[0] for p in engine.pending.values()]==[first]
    if second_ready:
        store.verification.batch([second])
    else:
        # A slow verification must not keep capacity idle indefinitely.
        engine.admission_grace_until=0
    engine.tick()
    assert [p[0] for p in engine.pending.values()]==[first,second if second_ready else first]
