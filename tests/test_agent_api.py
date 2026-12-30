"""Web API grants, ownership and the data-only authoring boundary."""
import copy
import json
import time

from fastapi.testclient import TestClient
import pytest

from polar_sim import api_tokens
from polar_sim.agent_programs import EXAMPLES,scaffold
from polar_sim.web import create_app
from test_accounts import setup,post,login,create,PASSWORD


@pytest.fixture
def service(tmp_path,monkeypatch):
    monkeypatch.setenv('POLARSIM_PROGRAM_DIR',str(tmp_path/'programs'))
    app=create_app(tmp_path/'data',start_engine=False)
    with TestClient(app) as c:
        setup(app,c)
        yield c


def token(c,scopes=('read',)):
    return post(c,'tokens',name='Example agent',password=PASSWORD,days=2,scopes=list(scopes))


def bearer(t):
    return {'Authorization':'Bearer '+t['token']}


def test_scope_allows_read_but_never_admin_or_token_management(service):
    c=service
    info=token(c)
    h=bearer(info)
    c.headers.pop('X-CSRF-Token')
    response=c.get('/api/agent/context',headers=h)
    assert response.json()['scopes']==['read'] and response.json()['installation'] is None
    assert c.get('/api/tokens',headers=h).status_code==403
    for path in ('admin/accounts','auth/status','system','updates/upload','backups/jobs'):
        assert c.get('/api/'+path,headers=h).status_code==403
    for path in ('tokens','auth/login','auth/logout','auth/profile','tokens/1/revoke','local/stop',
                 'delete-intents','resources','experiments','templates','programs/import','agent/programs/stage'):
        assert c.post('/api/'+path,headers=h,json={}).status_code==403,path
    assert c.post('/api/experiments/preview',headers=h,json=dict(config=dict(
        source_bits=128,waveform=dict(model='ofdm'),snrs=[1],batch_size=7))).is_success
    # Sending a bad credential must not fall back to a valid admin cookie.
    for raw in ('Bearer invalid','Basic abc','Bearer '+info['token'][:-1]+'*'):
        assert c.get('/api/agent/context',headers={'authorization':raw}).status_code==401
    assert c.post('/api/templates',json={}).status_code==403
    assert c.post('/api/templates/check',json={},headers=dict(h,Origin='https://bad.test')).status_code==403


def test_issued_once_expiration_revocation_and_restart(service,tmp_path):
    c=service
    assert c.post('/api/tokens',json=dict(name='invalid',password='bad')).status_code==403
    for changes in (dict(scopes=['admin']),dict(days=0),dict(days=366),dict(scopes=['read','read']),dict(name='')):
        req=dict(name='qa',password=PASSWORD)
        assert c.post('/api/tokens',json=req|changes).status_code==400
    info=token(c,('run','programs'))
    h=bearer(info)
    path=tmp_path/'data'/'settings.json'
    assert info['token'] not in path.read_text('utf8')
    assert info['token'] not in c.get('/api/tokens').text
    assert 'digest' not in c.get('/api/tokens').text
    settings=json.loads(path.read_bytes())
    assert api_tokens.authenticate(settings,info['token'])['scopes']==['read','run','programs']
    settings[api_tokens.KEY][info['id']]['expires']=time.time()-1
    assert api_tokens.authenticate(settings,info['token']) is None
    with TestClient(create_app(tmp_path/'data',start_engine=False)) as fresh:
        assert fresh.get('/api/agent/context',headers=h).is_success
    assert post(c,'tokens/'+info['id']+'/revoke')['revoked']
    assert c.get('/api/agent/context',headers=h).status_code==401


def test_group_and_user_ceiling_and_owner_isolation(service):
    c=service
    admin=token(c,('run',))
    member=create(c,'student')
    guest=create(c,'viewer',group='guest')
    login(c,member['email'])
    assert not c.get('/api/tokens').json()['items']
    assert c.post('/api/tokens/'+admin['id']+'/revoke',json={}).status_code==404
    assert c.post('/api/tokens',json=dict(name='try',password=PASSWORD,scopes=['programs'])).status_code==400
    runner=token(c,('run',))
    data=dict(start=False,config=dict(source_bits=16,waveform=dict(model='otfs'),snrs=[2],batch_size=4))
    result=c.post('/api/experiments',json=data,headers=bearer(runner))
    assert result.is_success,result.text
    sid=result.json()['id']
    assert c.get('/api/sequences/'+sid,headers=bearer(runner)).is_success
    assert c.get('/api/sequences/'+sid,headers=bearer(admin)).status_code==404
    assert c.get('/api/sequences',headers=bearer(admin)).json()==[]
    login(c,guest['email'])
    assert c.get('/api/tokens').json()['available']==['read','templates']
    t=token(c,('templates',))
    assert c.post('/api/templates',headers=bearer(t),json=dict(name='My template',recipe=dict(config=data['config']))).is_success
    assert c.post('/api/experiments',headers=bearer(t),json=data).status_code==403
    login(c)
    post(c,'admin/accounts/'+member['id'],disabled=True)
    assert c.get('/api/agent/context',headers=bearer(runner)).status_code==401


def test_data_only_authoring_and_exact_staging(service,tmp_path):
    c=service
    h=bearer(token(c,('programs',)))
    for role in EXAMPLES:
        response=c.get('/api/agent/examples',headers=h,params=dict(role=role,identity='new_'+role))
        assert response.is_success,response.text
        draft=response.json()['package']
        draft['source']='raise RuntimeError("never execute during staging")\n'+draft['source']
        check=c.post('/api/agent/programs/check',json=dict(package=draft),headers=h)
        assert check.is_success and not check.json()['executed'] and not check.json()['installed']
        req=dict(package=draft,archive_sha256=check.json()['archive_sha256'])
        staged=c.post('/api/agent/programs/stage',json=req,headers=h)
        assert staged.is_success,staged.text
        assert staged.json()['status']=='awaiting_local_test'
        assert (tmp_path/'data'/staged.json()['file']).exists()
        req['package']['readme']['en']+='changed'
        assert c.post('/api/agent/programs/stage',json=req,headers=h).status_code==400
    assert not (tmp_path/'programs').exists()
    assert len(list((tmp_path/'data/exports/program-inbox').glob('*.zip')))==5
    assert not c.get('/api/agent/programs',params=dict(query='new_'),headers=h).json()['items']
    for url in ('/api/agent/programs/install','/api/agent/programs/test'):
        assert c.post(url,json=req,headers=h).status_code==403


def test_search_and_malformed_packages(service):
    c=service
    h=bearer(token(c))
    for kind in EXAMPLES:
        page=c.get('/api/agent/programs',headers=h,params=dict(role=kind,limit=1,details=True))
        assert page.is_success
        assert page.json()['items'][0]['role']==kind and 'parameters' in page.json()['items'][0]
    draft=scaffold('decoder')
    for override in (dict(source='def build_decoder(): pass'),dict(source='oops ('),
                     dict(source=[]),dict(manifest=dict(draft['manifest'],id='../invalid')),
                     dict(readme={'../../x':'bad'}),dict(file='unknown')):
        bad=copy.deepcopy(draft)|override
        resp=c.post('/api/agent/programs/check',headers=h,json=dict(package=bad))
        assert resp.status_code==400,resp.text
    assert c.get('/api/agent/contract?topic=../../secret',headers=h).status_code==400
    for topic in ('programs','waveforms','api','manual','agent'):
        for lang in ('en','zh-CN'):
            doc=c.get('/api/agent/contract',headers=h,params=dict(topic=topic,lang=lang))
            assert doc.is_success and doc.json()['markdown'].startswith('# ')
