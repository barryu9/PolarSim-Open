"""First-edition causal model, flat files, live budgets and isolated exports."""
import csv
from copy import deepcopy
import hashlib
import io
import json
import re
import time
import zipfile

from fastapi.testclient import TestClient
import numpy as np
import pytest

from polar_sim.decoder import run_chunk
from polar_sim.engine import Engine, Sequence
from polar_sim.generator import generate
from polar_sim.model import normalize_code
from polar_sim.store import Store
from polar_sim.web import create_app


def small_code():return dict(N=16,payload=8,profile=list(range(8,16)),name='first edition')
def point(store,snrs=(1,),Ls=(4,),start=False):
    c=store.import_codes(small_code())[0]
    s=store.create_sequence('independent experiment')
    tasks=store.create_batch(s['id'],[c['code_hash']],list(Ls),dict(snrs=list(snrs),seed='12345',
        min_frames=8,max_frames=32,extended_max_frames=64,auto_extend=False,chunk_size=8,batch_size=3),start=start)
    return c,s,tasks
def commit(store,t,i=0,n=8):
    t=store.get_task(t['id'])
    r=run_chunk(t['id'],t['codes'][0],t['config'],0,i,n)
    store.commit(t,r)
    return r


@pytest.mark.parametrize('method',['pw','rm_pw','bec','ga','rm_ga','5g'])
def test_any_profile_method_can_build_pac_or_zero_constraints(method):
    a=generate(dict(N=32,payload=16,family='polar',method=method))
    b=generate(dict(N=32,payload=16,family='pac',method=method,pac_generator=[1,1,1]))
    assert a['profile']==b['profile'] and a['schema_version']==b['schema_version']==1
    assert a['support']=={} and b['support']
    expanded=deepcopy(b);expanded.pop('pac_generator');expanded['family']='polar_subcode'
    same=normalize_code(expanded)
    assert same['code_hash']==b['code_hash'] and same.get('pac_generator')
    assert normalize_code(same)['support']==b['support']
    if method=='5g':assert b['metadata']['construction']['full_nr_chain'] is False


def test_causal_freeze_elimination_and_family_are_derived():
    a=normalize_code(dict(N=8,profile=[1,3,5,7],family='polar',expressions='u[4] = u[1] ^ u[3]\nu[6] = u[4] ^ u[1]'))
    assert a['support']=={'4':[1,3],'6':[3]}
    assert a['family']!='polar'
    with pytest.raises(ValueError,match='更早'):
        normalize_code(dict(N=8,profile=[1,3,5,7],support={'4':[5]}))
    with pytest.raises(ValueError,match='不能赋值'):
        normalize_code(dict(N=8,profile=[1,3,5,7],expressions='u[3] = u[1]'))


def test_same_expanded_and_shorthand_code_cannot_coexist(tmp_path):
    store=Store(tmp_path)
    c=generate(dict(N=32,payload=16,family='pac',method='5g'))
    store.import_codes(c)
    c.pop('pac_generator');c['name']='renamed';c['family']='polar_subcode'
    with pytest.raises(ValueError,match='重复码'):store.import_codes(c)


def test_timestamp_ids_flat_groups_and_reload(tmp_path):
    store=Store(tmp_path);c,s,tasks=point(store,snrs=(0,1,2),Ls=(4,8))
    assert re.fullmatch(r'squence_[0-9]{17}',s['id']) and len({t['id'] for t in tasks})==6
    assert len({t['relative_folder'] for t in tasks})==1
    folder=store.task_dir(tasks[0]['id'])
    assert folder.parent==store.sequence_dir(s['id']) and re.fullmatch(r'code_[0-9]{17}',folder.name)
    data=json.loads((folder/'tasks.json').read_text(encoding='utf-8'))
    assert len(data['tasks'])==6
    assert not list(tmp_path.rglob('sampling.json')) and not list(tmp_path.rglob('task.json'))
    for t in tasks:commit(store,t)
    store.publish(tasks[0]['id'])
    from polar_sim import __version__
    rows=list(csv.DictReader(io.StringIO((folder/('fer-v'+__version__+'.csv')).read_text(encoding='utf-8-sig'))))
    assert len(rows)==6 and {row['L'] for row in rows}=={'4','8'}
    assert all(row['frames']=='8' for row in rows)
    recovered=Store(tmp_path)
    for t in tasks:recovered.audit_task(t['id'])
    assert not recovered.file_errors and recovered.get_sequence(s['id'])['total_frames']==48
    assert all(len(str(p.relative_to(tmp_path)))<160 for p in tmp_path.rglob('*'))


def test_deleting_one_shared_group_task_keeps_siblings(tmp_path):
    store=Store(tmp_path);c,s,tasks=point(store,snrs=(0,1))
    for t in tasks:commit(store,t)
    sibling=store.chunk_record(tasks[1]['id'],0)
    before=sibling.archive_bytes()
    store.delete('task',tasks[0]['id'])
    assert sibling.archive_bytes()==before
    assert store.get_sequence(s['id'])['tasks_count']==1
    store.audit_task(tasks[1]['id'])


def test_shared_json_manual_metadata_edits_and_invalid_sampling(tmp_path):
    store=Store(tmp_path);c,s,tasks=point(store)
    path=store.task_dir(tasks[0]['id'])/'tasks.json'
    raw=json.loads(path.read_text(encoding='utf-8'));raw['tasks'][0]['name']='manually renamed'
    path.write_text(json.dumps(raw),encoding='utf-8');store.reload()
    assert store.get_task(tasks[0]['id'])['name']=='manually renamed'
    raw['tasks'][0]['document']['config']['seed']='999'
    path.write_text(json.dumps(raw),encoding='utf-8');store.reload()
    assert store.file_errors and 'sampling_hash' in store.file_errors[0]['error']


def test_budget_changes_do_not_change_sampling_and_reject_stale_update(tmp_path):
    store=Store(tmp_path);c,s,tasks=point(store);t=tasks[0];commit(store,t)
    engine=Engine(store);original=deepcopy(t['document'])
    changed=engine.update_budgets(t['id'],dict(budget=dict(max_frames=24),expected_revisions={t['id']:0}))[0]
    assert changed['cap']==24 and changed['document']==original and changed['budget_revision']==1
    with pytest.raises(ValueError,match='另一操作'):
        engine.update_budgets(t['id'],dict(budget=dict(max_frames=16),expected_revisions={t['id']:0}))
    with pytest.raises(ValueError,match='已提交'):
        engine.update_budgets(t['id'],dict(budget=dict(min_frames=1,max_frames=7)))
    store.status(t['id'],'completed')
    updated=engine.update_budgets(t['id'],dict(budget=dict(max_frames=48,extended_max_frames=64)))[0]
    assert updated['status']=='queued' and updated['document']==original


def test_decrease_during_inflight_work_truncates_at_exact_new_cap(tmp_path):
    store=Store(tmp_path);c,s,tasks=point(store,start=True);t=tasks[0]
    store.status(t['id'],'running');engine=Engine(store)
    context=Sequence(store.get_task(t['id']),3);engine.contexts[t['id']]=context
    reserved=[context.reserve() for _ in range(3)]
    assert [r[1] for r in reserved]==[0,1,2]
    engine.update_budgets(t['id'],dict(budget=dict(max_frames=10)))
    result2=run_chunk(t['id'],c,t['config'],0,2,8)
    assert context.receive(result2,store)==0
    for index in (0,1):context.receive(run_chunk(t['id'],c,t['config'],0,index,8),store)
    final=store.get_task(t['id'])
    assert final['total_frames']==10 and final['points'][0]['next_chunk']==2 and context.done()
    marker=store.chunk_record(t['id'],1)
    assert marker.metadata()['frames']==2
    store.audit_task(t['id']);assert store.get_task(t['id'])['total_frames']==10
    first=store.chunk_record(t['id'],0).metadata_bytes()
    engine.update_budgets(t['id'],dict(budget=dict(max_frames=24)))
    assert context.reserve()[1]==2
    context.receive(run_chunk(t['id'],c,t['config'],0,2,8),store)
    assert store.get_task(t['id'])['total_frames']==18 and store.chunk_record(t['id'],0).metadata_bytes()==first


def auth(client,app):
    assert client.post('/api/auth/setup',json=dict(token=app.state.auth.bootstrap,password='first-edition-test-password')).is_success
    result=client.post('/api/auth/login',json=dict(password='first-edition-test-password')).json()
    client.headers['x-csrf-token']=result['csrf']


def test_api_budget_group_exports_selected_chunks_and_delete(tmp_path):
    app=create_app(tmp_path,start_engine=False);store=app.state.store
    c=store.import_codes(small_code())[0];s=store.create_sequence('API experiment')
    tasks=store.create_batch(s['id'],[c['code_hash']],[4],dict(snrs=[0,1],min_frames=8,max_frames=16,extended_max_frames=32,auto_extend=False,chunk_size=8,batch_size=3),start=False)
    for t in tasks:commit(store,t)
    with TestClient(app) as client:
        auth(client,app)
        for path in ['/sequences','/sequences/'+s['id'],'/editor']:
            assert client.get(path).is_success
        r=client.post('/api/sequences/'+s['id']+'/budget',json=dict(budget=dict(max_frames=24)))
        assert r.is_success,r.text
        for url,count in [('/api/tasks/'+tasks[0]['id']+'/export?scope=all',1),('/api/sequences/'+s['id']+'/export?scope=all',2)]:
            response=client.get(url);assert response.is_success,response.text
            with zipfile.ZipFile(io.BytesIO(response.content)) as z:
                assert len([p for p in z.namelist() if p.endswith('.npz')])==count
                for entry in json.loads(z.read('export_manifest.json'))['files']:
                    assert hashlib.sha256(z.read(entry['path'])).hexdigest()==entry['sha256']
        r=client.post('/api/delete-intents',json=dict(kind='chunks',id=tasks[0]['id']));assert r.is_success
        r=client.post('/api/delete-confirm',json=dict(token=r.json()['token'],confirm_name=tasks[0]['name']));assert r.is_success,r.text
        assert not store.chunk_marker(tasks[0]['id'],c['code_hash'],0,0).exists()
        assert store.chunk_record(tasks[1]['id'],0).archive_bytes()


def test_live_thread_pool_runs_multiple_sequences_and_heartbeat(tmp_path):
    app=create_app(tmp_path)
    with TestClient(app) as client:
        auth(client,app)
        system=client.get('/api/system').json()
        assert client.post('/api/resources',json=dict(mode='thread',workers=2,core_count=min(2,system['hardware']['available_cpus']),max_active_sequences=2)).is_success
        c=client.post('/api/codes',json=dict(code=small_code())).json()[0]
        ids=[]
        for name in ['first independent page','second independent page']:
            seq=client.post('/api/sequences',json=dict(name=name)).json();ids.append(seq['id'])
            result=client.post('/api/sequences/'+seq['id']+'/tasks/batch',json=dict(code_ids=[c['code_hash']],list_sizes=[4,8],config=dict(snrs=[0,1],min_frames=8,max_frames=32,extended_max_frames=64,auto_extend=True,chunk_size=8,batch_size=3)))
            assert result.is_success,result.text
        # The workstation can already be saturated by the user's research pool.
        until=time.monotonic()+90
        while time.monotonic()<until:
            seqs=[client.get('/api/sequences/'+sid).json() for sid in ids]
            assert not any(t['status']=='failed' for seq in seqs for t in seq['tasks'])
            if all(seq['status']=='completed' for seq in seqs):break
            time.sleep(.1)
        else:pytest.fail('shared scheduler timed out: '+repr([(s['status'],[(t['status'],t['total_frames']) for t in s['tasks']]) for s in seqs]))
        assert all(seq['total_frames']==256 for seq in seqs)
        runtime=client.get('/api/system').json()['runtime']
        assert runtime['scheduler_alive'] and time.time()-runtime['heartbeat_at']<3
        assert runtime['last_commit_at'] and runtime['cpu_per_core']
        assert client.post('/api/sequences/'+ids[0]+'/resume',json={}).json()['tasks_count']==4
