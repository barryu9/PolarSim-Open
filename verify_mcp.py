"""Independent MCP client smoke test. The only out-of-band steps are server setup and token management."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx
from polar_sim import __version__

ROOT=Path(__file__).resolve().parent
TAG='v'+__version__.replace('.','')
PROTOCOL='2026-07-28'


class Client:
    def __init__(self,process,reader):
        self.process=process
        self.reader=reader
        self.serial=0

    def rpc(self,method,**params):
        self.serial+=1
        meta={'io.modelcontextprotocol/protocolVersion':PROTOCOL,
              'io.modelcontextprotocol/clientCapabilities':{},
              'io.modelcontextprotocol/clientInfo':dict(name='PolarSim-acceptance',version='1.0')}
        request=dict(jsonrpc='2.0',method=method,id=self.serial,params=dict(params,_meta=meta))
        self.process.stdin.write((json.dumps(request,ensure_ascii=False)+'\n').encode())
        self.process.stdin.flush()
        line=self.reader.submit(self.process.stdout.readline).result(timeout=95)
        assert line,('MCP exited',self.process.poll())
        output=json.loads(line)
        assert output['id']==self.serial and output['jsonrpc']=='2.0' and 'error' not in output,output.get('error')
        assert output['result']['resultType']=='complete'
        return output['result']

    def call(self,tool,*,error=False,**args):
        data=self.rpc('tools/call',name=tool,arguments=args)
        assert data['isError'] is error,(tool,data['content'][0]['text'][:500])
        result=data['structuredContent']
        assert result==json.loads(data['content'][0]['text'])
        return result


@contextmanager
def session(scratch,source):
    data=scratch/'data'
    exe=ROOT/f'release/PolarSim-v{__version__}-Portable-Windows-x64/app/PolarSim.exe'
    if (ROOT.parent/'app/PolarSim.exe').is_file():exe=ROOT.parent/'app/PolarSim.exe'
    launch=[sys.executable,ROOT/'launcher.py'] if source else [exe]
    env=dict(os.environ,POLARSIM_PROGRAM_DIR=str(scratch/'programs'),POLARSIM_API_TOKEN='')
    pw=secrets.token_urlsafe(24)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    url=f'http://127.0.0.1:{port}'
    with (scratch/'output.log').open('wb') as log,httpx.Client(base_url=url,timeout=25,trust_env=False) as web:
        service=subprocess.Popen([*launch,'--data',data,'--port',str(port)],env=env,stdout=log,stderr=log)
        def post(path,**params):
            r=web.post('/api/'+path,json=params)
            r.raise_for_status()
            return r.json()
        try:
            for _ in range(250):
                assert service.poll() is None,'Server exited before startup'
                try:
                    if web.get('/api/health').is_success:break
                except httpx.HTTPError:pass
                time.sleep(.15)
            else:raise TimeoutError('Cannot start isolated manager')
            setup=json.loads((data/'first_login.json').read_bytes())['setup_token']
            post('auth/setup',token=setup,email='test@example.test',password=pw)
            web.headers['X-CSRF-Token']=post('auth/login',email='test@example.test',password=pw)['csrf']
            post('resources',mode='thread',workers=1,core_count=1,max_active_sequences=1)
            entry=post('tokens',name='Agent validation',password=pw,days=1,scopes=['templates','run','programs'])
            cmd=[*launch,'--mcp','--allow-local-programs','--server-url',url,'--data',data]
            with ThreadPoolExecutor(1) as reader:
                child=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,
                                          env=dict(env,POLARSIM_API_TOKEN=entry['token']))
                try:
                    client=Client(child,reader)
                    yield client,exe
                    post('tokens/'+entry['id']+'/revoke')
                    assert '401' in client.call('program_search',error=True)['error']
                    assert len(client.rpc('tools/list')['tools'])==4
                finally:
                    child.stdin.close()
                    try:child.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                    child.stdout.close()
                    assert child.returncode==0
        finally:
            if service.poll() is None:
                try:
                    local=json.loads((data/'local_control.json').read_bytes())
                    web.post('/api/local/stop',headers={'X-Local-Token':local['token']}).raise_for_status()
                    service.wait(timeout=25)
                finally:
                    if service.poll() is None:
                        service.kill()
                        service.wait()


def exercise(agent,summary):
    server=agent.rpc('server/discover')
    assert server['_meta']['io.modelcontextprotocol/serverInfo']['version']==__version__
    summary['protocol']=PROTOCOL
    summary['tools']=[t['name'] for t in agent.rpc('tools/list')['tools']]
    assert 'program_install' in summary['tools']
    summary['resources']=len(agent.rpc('resources/list')['resources'])
    assert agent.rpc('resources/read',uri='polarsim://docs/programs/en')['contents'][0]['text'].startswith('#')
    assert agent.rpc('prompts/get',name='design_program',arguments=dict(role='waveform',goal='QPSK'))['messages']
    intro=agent.call('start_here')
    assert intro['connection']['local_programs']
    assert 'batch' in agent.call('read_guide',topic='waveforms')['markdown']
    reports={}
    refs={}
    for role in intro['examples']:
        print('Checking',role,flush=True)
        identity='lab_'+role
        package=agent.call('program_scaffold',role=role,identity=identity)['package']
        package['manifest']['name']='Experimental '+role
        package['source']+='\n# Experiment using a stable batch contract.\n'
        if role=='design':package['manifest']['linear']=True
        if role=='waveform':
            # Change the sample receiver and transmitter by the same phase rotation.
            package['source']=package['source'].replace('def transmit(', 'def base_transmit(').replace(
                'def receive(', 'def base_receive(')
            package['source']+='\ndef transmit(bits,ctx,params):\n    return 1j*base_transmit(bits,ctx,params)\n'
            package['source']+='\ndef receive(samples,side,ctx,params):\n    return base_receive(-1j*samples,side,ctx,params)\n'
        if role=='channel':
            bad=dict(package,source="def channel(context,parameters):\n    raise ValueError('Bad channel')\n")
            bad_zip=agent.call('program_check',package=bad)['archive_sha256']
            agent.call('program_stage',package=bad,archive_sha256=bad_zip)
            agent.call('program_install',archive_sha256=bad_zip,confirm_trusted=True,error=True)
            assert not agent.call('program_search',query=identity)['items']
            summary['bad_code_rejected']=True
        report=agent.call('program_check',package=package)
        assert not report['executed'] and not report['warnings'],report['warnings']
        archive=report['archive_sha256']
        staged=agent.call('program_stage',package=package,archive_sha256=archive)
        assert staged['status']=='awaiting_local_test'
        if role=='decoder':
            test=agent.call('program_test',archive_sha256=archive,confirm_trusted=True)
            assert test['passed'] and not test['installed']
            assert not agent.call('program_search',query=identity)['items']
        accepted=agent.call('program_install',archive_sha256=archive,confirm_trusted=True)
        assert accepted['installed'] and accepted['passed']
        [ref]=agent.call('program_search',query=identity,details=True)['items']
        assert ref['sha256']==report['fingerprint']==accepted['sha256']
        refs[role]=ref
        reports[role]={k:accepted[k] for k in ('checks','performance','sha256')}
    summary['programs']=reports

    def complete(seq,frames):
        for _ in range(200):
            row=agent.call('sequence_get',id=seq['id'])
            jobs=row['tasks']['items']
            assert jobs and not any(t['status']=='failed' for t in jobs),jobs
            if all(t['total_frames']==frames for t in jobs):return jobs
            time.sleep(.1)
        raise TimeoutError(str(jobs)[:450])

    code=agent.call('code_generate',request=dict(design=refs['design']['id'],design_version='1.0.0',save=True))
    assert agent.call('code_list',query=code['code_hash'])['total']==1
    assert agent.call('code_encode',request=dict(code=code,message=[1]))['codeword']==[1]*code['N']
    def role(k):return dict(model=refs[k]['id'],version='1.0.0')
    config=dict(snrs=[1],seed='9223372036854775807',max_frames=37,chunk_size=16,batch_size=7,adaptive=False,timing=True)
    recipe=dict(task_type='statistics',code_ids=[code['code_hash']],list_sizes=[1],
        metrics=['FER','BER','design.distance','decoder.margin','waveform.swing','channel.noise','decoder.time_us'],
        config=dict(config,decoder=refs['decoder']['id'],decoder_version='1.0.0',waveform=role('waveform'),channel=role('iq_channel')))
    plan=agent.call('template_check',definition=dict(name='All four modules',recipe=recipe,editable=['seed','snrs']))
    template=agent.call('template_save',definition=plan['definition'])
    assert agent.call('template_get',id=template['id'])['revision']==1
    opts=dict(id=template['id'],request=dict(values={},revision=1,start=True))
    loop=agent.call('template_preview',id='waveform-loopback',request=dict(revision=1,start=False))
    signal=agent.call('signal_trace',**loop['sample_request'],frames=2)
    bits=agent.call('bit_trace',**loop['sample_request'],frames=2)
    assert signal['geometry']['samples']==36 and signal['bit_errors']==0
    assert bits['bit_total']==250 and not bits['encoded'] and not bits['bit_errors']
    comp=agent.call('template_preview',id='waveforms',request=dict(revision=1,start=False))
    arms=[agent.call('signal_trace',**dict(comp['sample_request'],variant=i,frames=1))['waveform'] for i in range(3)]
    assert arms==['ofdm','otfs','afdm']
    summary['template_trace']=dict(waveforms=arms,loopback_bits=bits['bit_total'],samples_per_frame=signal['geometry']['samples'])
    proposal=agent.call('template_preview',**opts)
    assert not proposal['invalid_metrics']
    run=agent.call('template_run',**opts,plan_hash=proposal['plan_hash'])
    [job]=complete(run,37)
    points=agent.call('task_statistics',id=job['id'])['points'][0]['metrics']
    for key in recipe['metrics']:assert points[key]['complete'],key
    summary['all_external_chain']=dict(frames=37,metrics=recipe['metrics'])
    assert agent.call('signal_trace',task_id=job['id'],frames=1)['samples']['rx']
    ordinary=dict(recipe,metrics=['FER','BER','channel.flips','decoder.margin'],
                  config={**recipe['config'],'channel':role('channel')})
    ordinary['config'].pop('waveform')
    direct=agent.call('experiment_preview',experiment=ordinary)
    completed=agent.call('experiment_run',experiment=ordinary,plan_hash=direct['plan_hash'])
    [t]=complete(completed,37)
    assert agent.call('task_statistics',id=t['id'])['points'][0]['metrics']['channel.flips']['complete']
    assert agent.call('bit_trace',task_id=t['id'],frames=2)['all_zero']
    assert agent.call('bit_trace',task_id=job['id'],frames=2)['encoded']
    summary['direct_llr_frames']=37
    reference=dict(code_ids=[code['code_hash']],metrics=['FER','BER','channel.codeword_weight'],
        config=dict(decoder='hard_bits',snrs=[0],adaptive=False,max_frames=17,batch_size=7,chunk_size=9,
                    channel=dict(model='llr-input',parameters=dict(source='ones',flips='0'))))
    first=agent.call('bit_trace',experiment=reference,frames=2)
    assert first['encoded'] and first['wrong']==[0]
    checked=agent.call('experiment_preview',experiment=reference)
    [sample]=complete(agent.call('experiment_run',experiment=reference,plan_hash=checked['plan_hash']),17)
    assert agent.call('bit_trace',task_id=sample['id'],frames=2)==first
    assert agent.call('task_statistics',id=sample['id'])['points'][0]['metrics']['BER']['value']==1/first['N']
    summary['encoder_only_with_controlled_sign_flip']=17
    compare=dict(task_type='comparison',axis='waveform',fairness='paired',common=dict(source_bits=128,
        snrs=[1],seed='724',max_frames=41,batch_size=7,chunk_size=16,channel=dict(model='iq_awgn')),
        variants=[dict(waveform=dict(model=k)) for k in ('ofdm','otfs','afdm')],metrics=['BER','waveform.evm_pct'])
    preview=agent.call('experiment_preview',experiment=compare)
    result=agent.call('experiment_run',experiment=compare,plan_hash=preview['plan_hash'])
    assert len(complete(result,41))==3
    series=agent.call('metric_curves',sequence_ids=[result['id']],metrics=compare['metrics'])
    assert series['total']==3 and series['comparison']['fairness']=='paired'
    summary['waveform_comparison']=dict(frames=41,arms=3)
    assert agent.call('template_from_sequence',sequence_id=result['id'])
    assert agent.call('sequence_list')['total']==4
    ref={k:refs['waveform'][k] for k in ('kind','id','version','sha256')}
    intent=agent.call('program_uninstall_preview',**ref)
    assert not agent.call('program_uninstall',**ref,confirm=intent['program'],token=intent['token'])['installed']
    assert agent.call('signal_trace',task_id=job['id'],frames=1)['samples']['tx']
    summary['retained_trace']=True
    summary['requests']=agent.serial


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',action='store_true')
    args=parser.parse_args()
    report=dict(version=__version__,run='source' if args.source else 'frozen')
    with TemporaryDirectory(dir=ROOT,prefix='.mcp-check-') as tmp:
        with session(Path(tmp),args.source) as (client,exe):
            exercise(client,report)
            if not args.source:report['executable_sha256']=sha256(exe.read_bytes()).hexdigest()
    report.update(passed=True,revocation=True,temporary_fixtures_removed=not Path(tmp).exists())
    suffix='_source' if args.source else ''
    (ROOT/f'{TAG}{suffix}_mcp_verification.json').write_text(json.dumps(report,indent=2)+'\n','utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('programs','tools')}))


if __name__=='__main__':main()
