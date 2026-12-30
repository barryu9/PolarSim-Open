"""Stdio protocol and authority boundaries without an external SDK or network."""
from io import BytesIO
import json
import os
import subprocess
import sys

import pytest

from polar_sim.mcp_server import MODERN,LEGACY,NAMESPACE,Protocol,run
from polar_sim.mcp_tools import Manager,TOOLS
from test_programs import ROOT


@pytest.fixture
def offline(tmp_path):
    client=Manager('http://127.0.0.1:8787','',tmp_path)
    try:yield Protocol(client)
    finally:client.close()


def modern(method='server/discover',seq=1,**params):
    return dict(jsonrpc='2.0',id=seq,method=method,params={'_meta':{
        NAMESPACE+'protocolVersion':MODERN,NAMESPACE+'clientCapabilities':{}},**params})


def test_modern_discovery_and_errors(offline):
    assert offline.handle(dict(jsonrpc='2.0',method='notifications/initialized')) is None
    data=offline.handle(modern())['result']
    assert data['supportedVersions']==[MODERN,*LEGACY]
    assert set(data['capabilities'])=={'tools','resources','prompts'}
    assert data['resultType']=='complete' and data['_meta'][NAMESPACE+'serverInfo']['name']=='polarsim'
    malformed=modern()
    malformed['params']['_meta'].pop(NAMESPACE+'clientCapabilities')
    assert offline.handle(malformed)['error']['code']==-32602
    unknown=modern('tools/list')
    unknown['params']['_meta'][NAMESPACE+'protocolVersion']='2030-01-01'
    assert offline.handle(unknown)['error']['code']==-32022
    assert offline.handle(modern('unknown'))['error']['code']==-32601
    assert offline.handle(modern('tools/call',name='unknown'))['error']['code']==-32602
    assert offline.handle(modern('tools/call',name='program_search',arguments={'query':'bsc'}))['result']['isError']
    assert offline.handle(modern('resources/read',uri='file:///settings.json'))['error']['code']==-32602


@pytest.mark.parametrize('version',LEGACY)
def test_initialize_and_legacy_output(offline,version):
    req=dict(jsonrpc='2.0',id='x',method='initialize',params=dict(protocolVersion=version,capabilities={},
        clientInfo=dict(name='pytest',version='1')))
    assert offline.handle(req)['result']['protocolVersion']==version
    offline.handle(dict(jsonrpc='2.0',method='notifications/initialized'))
    intro=offline.handle(dict(jsonrpc='2.0',id=2,method='tools/call',params=dict(name='start_here')))['result']
    assert 'resultType' not in intro
    assert json.loads(intro['content'][0]['text'])['experiment']['config']['source_bits']==128
    assert ('structuredContent' in intro)==(version in LEGACY[:2])


def test_resources_prompts_and_standalone_editor(offline):
    rs=offline.handle(modern('resources/list'))['result']['resources']
    assert len(rs)>=15
    for resource in rs:
        data=offline.handle(modern('resources/read',uri=resource['uri']))['result']['contents'][0]
        assert data['uri']==resource['uri'] and len(data['text'])>200
    prompts=offline.handle(modern('prompts/list'))['result']['prompts']
    assert len(prompts)==2
    assert 'batch' in offline.handle(modern('prompts/get',name='design_program',
                 arguments=dict(role='waveform',goal='zero noise')))['result']['messages'][0]['content']['text']
    listed=offline.handle(modern('tools/list'))['result']['tools']
    assert {t['name'] for t in listed}=={'start_here','read_guide','program_scaffold','program_check'}
    for t in TOOLS.values():
        assert t['inputSchema']['type']=='object'
        assert set(t['inputSchema'].get('required',()))<=t['inputSchema']['properties'].keys()
    result=offline.manager.call('program_scaffold',dict(role='design',identity='own_ira'))
    assert offline.manager.call('program_check',dict(package=result['package']))['executed'] is False
    with pytest.raises(PermissionError):offline.manager.call('program_install',dict(archive_sha256='1'*64,confirm_trusted=True))
    for name,data in (('program_install',dict(archive_sha256='1'*64,confirm_trusted=False)),
            ('program_scaffold',dict(role='decoder',identity='../escape')),('template_get',dict(id='../tokens')),
            ('task_control',dict(target='task',id='ok',action='delete')),('experiment_run',dict(experiment={})),
            ('read_guide',dict(topic='../settings')),('sequence_list',dict(limit=True))):
        with pytest.raises(ValueError):offline.manager.call(name,data)


@pytest.mark.parametrize('url,local',[('http://example.test',False),('https://example.test',True),
    ('http://localhost:8787/api',True),('https://name:secret@example.test',False),('file:///tmp',False)])
def test_origin_validation(url,local,tmp_path):
    with pytest.raises(ValueError):Manager(url,'',tmp_path,local=local)


def test_framing_and_resilience(offline):
    source=BytesIO(b'{invalid\n[]\n'+b'x'*(8*1024*1024+1)+b'\n'+
        b'{"jsonrpc":"2.0","id":null,"method":"ping"}\n'+
        b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":[]}}\n'+
        b'{"jsonrpc":"2.0","method":"ping","id":4.5}\n'+
        json.dumps(modern('ping',6)).encode()+b'\n')
    output=BytesIO()
    run(offline,source,output)
    replies=[json.loads(s) for s in output.getvalue().splitlines()]
    assert [r['error']['code'] for r in replies[:-1]]==[-32700,-32600,-32600,-32600,-32600]
    assert replies[-1]['id']==6 and replies[-1]['result']['resultType']=='complete'


def test_real_launcher_stdout_is_only_json(tmp_path):
    request=[modern(),modern('tools/list',2),modern('tools/call',3,name='program_scaffold',
             arguments=dict(role='decoder',identity='decoder_sample'))]
    done=subprocess.run([sys.executable,ROOT/'launcher.py','--mcp','--data',tmp_path/'absent'],
          cwd=tmp_path,env=dict(os.environ,POLARSIM_API_TOKEN='',POLARSIM_SERVER_URL='http://127.0.0.1:8787'),
          input=b''.join((json.dumps(r)+'\n').encode() for r in request),timeout=35,capture_output=True,check=True)
    results={p['id']:p['result'] for p in map(json.loads,done.stdout.splitlines())}
    assert results[3]['structuredContent']['package']['manifest']['id']=='decoder_sample'
    assert not (tmp_path/'absent').exists()
