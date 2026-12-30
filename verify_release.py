"""Acceptance test the real frozen Windows executable, using isolated disposable data."""
import csv
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import socket
import subprocess
import time
import uuid
import zipfile
from tempfile import TemporaryDirectory

import httpx
import psutil

from polar_sim import __version__
from polar_sim.segments import SegmentCatalog
from polar_sim.file_paths import StoragePath
ROOT=Path(__file__).resolve().parent
EXE=(ROOT.parent/'app/PolarSim.exe') if (ROOT.parent/'app/PolarSim.exe').exists() else ROOT/f'release/PolarSim-v{__version__}-Portable-Windows-x64/app/PolarSim.exe'
scratch=TemporaryDirectory(dir=ROOT,prefix='.frozen verification ')
DATA=Path(scratch.name)
with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    PORT=listener.getsockname()[1]
URL=f'http://127.0.0.1:{PORT}'
PASSWORD='disposable-release-test-'+uuid.uuid4().hex
report=dict(version=__version__,passed=False,
            executable_sha256=hashlib.sha256(EXE.read_bytes()).hexdigest())
server=None
logs=[]

def start():
    global server
    stream=(DATA/f'server-{len(logs)}.log').open('wb')
    logs.append(stream)
    server=subprocess.Popen([str(EXE),'--data',str(DATA),'--port',str(PORT)],stdout=stream,stderr=stream,cwd=EXE.parent)
    until=time.monotonic()+45
    while time.monotonic()<until:
        assert server.poll() is None, 'Frozen server exited unexpectedly; inspect '+str(DATA)
        try:
            if httpx.get(URL+'/api/health',timeout=1).json()['app']=='polar-simulation-manager':return
        except (httpx.HTTPError,ValueError,KeyError):pass
        time.sleep(.2)
    raise AssertionError('Frozen server did not become ready')

def crash():
    global server
    if server is None or server.poll() is not None:return
    process=psutil.Process(server.pid)
    # This exact Popen-owned process tree contains only this test's executable and workers.
    assert Path(process.exe()).resolve()==EXE.resolve()
    descendants=process.children(recursive=True)
    for item in descendants:item.kill()
    process.kill()
    psutil.wait_procs(descendants+[process],timeout=10)
    server.wait(timeout=10)
    server=None

@contextmanager
def login():
    with httpx.Client(base_url=URL,timeout=45) as client:
        response=client.post('/api/auth/login',json=dict(password=PASSWORD))
        response.raise_for_status()
        client.headers['x-csrf-token']=response.json()['csrf']
        yield client

def get(client,path):
    response=client.get(path)
    response.raise_for_status()
    return response.json()

def post(client,path,body):
    response=client.post(path,json=body)
    assert response.is_success,(path,response.status_code,response.text)
    response.raise_for_status()
    return response.json()

def wait_task(client,identity,predicate,timeout=60):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        task=get(client,'/api/tasks/'+identity)
        assert task['status']!='failed',task.get('error')
        if predicate(task):return task
        time.sleep(.08)
    raise AssertionError('Frozen task timed out')

def wait_sequence(client,identity,predicate,timeout=90):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        sequence=get(client,'/api/sequences/'+identity)
        assert all(t['status']!='failed' for t in sequence['tasks']),sequence
        if predicate(sequence):return sequence
        time.sleep(.08)
    raise AssertionError('Frozen sequence timed out')

def create_sequence(client,name,code,config):
    sequence=post(client,'/api/sequences',dict(name=name,description='Frozen first-edition acceptance'))
    tasks=post(client,'/api/sequences/'+sequence['id']+'/tasks/batch',dict(code_ids=[code['code_hash']],list_sizes=[4,8],config=config,start=True))
    assert len(tasks)==4 and all(len(t['points'])==1 for t in tasks)
    return get(client,'/api/sequences/'+sequence['id'])

try:
    result=subprocess.run([str(EXE),'--self-test'],cwd=EXE.parent,capture_output=True,text=True,encoding='utf-8',timeout=120,check=True)
    report['frozen_self_test']=json.loads(result.stdout.splitlines()[-1])
    assert report['frozen_self_test']['ok'] and report['frozen_self_test']['frames']==400
    assert all(p['console_window']==0 for p in report['frozen_self_test']['worker_consoles'])
    report['worker_no_console']=True
    start()
    setup=json.loads((DATA/'first_login.json').read_text(encoding='utf-8'))
    response=httpx.post(URL+'/api/auth/setup',json=dict(token=setup['setup_token'],password=PASSWORD))
    response.raise_for_status()
    with login() as client:
        system=get(client,'/api/system')
        assert system['disk_free']>0
        defaults=get(client,'/api/codes')
        assert defaults==[]
        report['default_codes']=len(defaults)
        assert 'id="workspace-navigation"' in client.get('/').text
        assert client.get('/app.js').status_code==200
        assert client.get('/workspace.js').status_code==200
        assert client.get('/plotting.js').status_code==200
        for path in ['/generator','/monitor.css','/monitor.js','/design.css','/design.js',
                     '/locale.js','/interface.js','/help?lang=en','/api/docs?lang=en']:
            response=client.get(path)
            assert response.status_code==200, path
            if 'lang=en' in path:
                assert 'lang="en"' in response.text
        report['bilingual_workbench_assets']=True
        plot_snapshot=dict(title='frozen plot export',axes=dict(xmin=0,xmax=2,ymin=.001,ymax=1,yscale='log',xticks=[0,1,2],yticks=[.001,.01,.1,1]),curves=[
            dict(id='frozen',label="中文 'label'",color='#078375',points=[dict(snr=0,fer=0,ci=[0,.08],frames=100,errors=0,seed='9223372036854775807'),dict(snr=1,fer=.12,ci=[.12,.12],ci_known=False,frames=None,errors=None)])])
        for language in ('python','matlab'):
            for mode in ('embedded','csv'):
                r=client.post('/api/plots/export-code',json=dict(language=language,data_mode=mode,snapshot=plot_snapshot))
                assert r.is_success and 'filename*=UTF-8' in r.headers['content-disposition']
                if mode=='csv':
                    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                        assert z.testzip() is None
                        script=z.read('plot.py' if language=='python' else 'polarsim_plot.m').decode('utf-8')
                        points=list(csv.DictReader(io.StringIO(z.read('plot_data.csv').decode('utf-8-sig'))))
                        assert points[0]['FER']=='0.0' and points[0]['plot_y']=='0.08' and points[0]['seed']=='9223372036854775807'
                        assert points[1]['frames']==points[1]['errors']==''
                else:
                    script=r.text
                    if language=='matlab':assert 'polarsim_plot_matlab_' in r.headers['content-disposition']
                if language=='python':
                    import ast
                    ast.parse(script)
                else:assert 'Interpreter' in script
        report['plot_code_exports_passed']=True
        assert get(client,'/api/plot-curves')==[]
        for mode in ('random','time'):
            seed=post(client,'/api/seeds/generate',dict(mode=mode))['seed']
            assert isinstance(seed,str) and 0<=int(seed)<2**63
        assert get(client,'/api/code-schema')['properties']['schema_version']['const']==1
        assert get(client,'/api/openapi.json')['paths']['/api/sequences/{identity}/tasks/batch']['post']['requestBody']
        assert client.get('/api/docs').status_code==200
        generated=post(client,'/api/codes/generate',dict(family='pac',N=16,payload=8,pac_generator=[1,1,1]))
        assert generated['family']=='pac' and generated['support']
        post(client,'/api/resources',dict(mode='process',workers=2,core_count=min(2,system['hardware']['available_cpus']),max_active_sequences=2))
        code=post(client,'/api/codes',dict(code=dict(N=256,profile=list(range(128,256)),family='polar',name='frozen restart test')))[0]
        config=dict(snrs=[0,1],seed='1234567890987654321',min_frames=1024,
                    max_frames=1024,extended_max_frames=2048,chunk_size=128,batch_size=37,
                    relative_halfwidth=.00001,alpha=.05,auto_extend=True)
        task=create_sequence(client,'Frozen crash-resume',code,config)
        identity=task['id']
        task=wait_sequence(client,identity,lambda t:0<t['total_frames']<8192 and t['status']=='running')
        job_ids=[t['id'] for t in task['tasks']]
        job_folders={t['id']:DATA/t['relative_folder'] for t in task['tasks']}
        crash()
    # The active segment can grow; all bytes present after the crash stay immutable.
    prefix={p.relative_to(DATA):(p.stat().st_size,hashlib.sha256(p.read_bytes()).digest())
            for job_id in job_ids for p in (job_folders[job_id]/'chunks').glob(job_id+'_*.psg')}
    assert prefix
    report['crash_prefix_files']=len(prefix)
    start()
    with login() as client:
        final=wait_sequence(client,identity,lambda t:t['status']=='completed',timeout=90)
        assert final['stage']=='extended' and final['total_frames']==8192
        assert all(p['frames']==2048 and p['next_chunk']==16 for t in final['tasks'] for p in t['points'])
        assert all(hashlib.sha256((DATA/p).read_bytes()[:length]).digest()==sha for p,(length,sha) in prefix.items())
        report['resumed_frames']=final['total_frames']
        report['prefix_unchanged']=True
        # Independent uninterrupted execution must give precisely the same error bitmap stream.
        post(client,'/api/resources',dict(mode='thread',workers=2,core_count=min(2,system['hardware']['available_cpus']),max_active_sequences=2))
        reference=create_sequence(client,'Frozen uninterrupted reference',code,config)
        reference=wait_sequence(client,reference['id'],lambda t:t['status']=='completed',timeout=90)
        import numpy as np
        def bits(sequence):
            output={}
            for task in sequence['tasks']:
                catalog=SegmentCatalog(StoragePath(DATA/task['relative_folder']/'chunks'),task['id'])
                for index in range(task['points'][0]['next_chunk']):
                    record=catalog.record(index)
                    with np.load(io.BytesIO(record.archive_bytes()),allow_pickle=False) as archive:
                        output[(task['points'][0]['EbN0_dB'],task['config']['list_size'],index)]=(archive['packed_errors'].copy(),archive['bit_errors'].copy(),archive['scl_errors'].copy())
            return output
        a,b=bits(final),bits(reference)
        assert len(a)==64 and a.keys()==b.keys() and all(np.array_equal(x,y,equal_nan=True) if x.dtype.names is None else all(np.array_equal(x[f],y[f],equal_nan=True) for f in x.dtype.names) for k in a for x,y in zip(a[k],b[k]))
        def counts(seq):return {(t['points'][0]['EbN0_dB'],t['config']['list_size']):tuple(t['points'][0][field] for field in ['frames','errors','bit_errors','bit_total','ber_frames','scl_frames','scl_errors','scl_pruned','scl_competition','scl_ml_higher_than_truth','scl_metric_misselection']) for t in seq['tasks']}
        assert counts(final)==counts(reference)
        report['crash_resume_equals_uninterrupted_thread']=True
        report['crash_resume_ber_equals_uninterrupted']=True
        report['crash_resume_diagnostics_equals_uninterrupted']=True
        response=client.get('/api/sequences/'+identity+'/csv')
        response.raise_for_status()
        rows=list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))
        assert len(rows)==4 and {row['L'] for row in rows}=={'4','8'}
        response=client.get('/api/sequences/'+identity+'/export?scope=all')
        response.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            manifest=json.loads(archive.read('export_manifest.json'))
            assert all(not any(t['id'] in name for t in reference['tasks']) for name in archive.namelist())
            assert len([p for p in archive.namelist() if p.endswith('.npz')])==64
            assert all(hashlib.sha256(archive.read(f['path'])).hexdigest()==f['sha256'] for f in manifest['files'])
            report['export_verified_files']=len(manifest['files'])
        cleanup_deadline=time.monotonic()+10
        while list((DATA/'exports').glob('*.zip')) and time.monotonic()<cleanup_deadline:time.sleep(.05)
        assert not list((DATA/'exports').glob('*.zip'))
        assert get(client,'/api/tasks/'+final['tasks'][0]['id']+'/chunks?code_hash='+code['code_hash']+'&snr_index=0')['total']==16
        assert final['metrics']['budget_eta_seconds']==0 and final['metrics']['average_frames_per_second']>0
        report['single_point_tasks']=4
        report['folder_storage']=not (DATA/'manager.sqlite3').exists()
        assert report['folder_storage']
        wide=post(client,'/api/codes/generate',dict(N=64,payload=8,crc=dict(width=24,polynomial='0x1864cfb'),method='5g',save=True))
        assert wide['K']==32 and wide['crc']['width']==24
        wide_sequence=post(client,'/api/sequences',dict(name='frozen CRC24'))
        post(client,'/api/sequences/'+wide_sequence['id']+'/tasks/batch',dict(code_ids=[wide['code_hash']],list_sizes=[4],config=dict(snrs=[0],seed='737',chunk_size=8,batch_size=3,min_frames=16,max_frames=16,extended_max_frames=16,auto_extend=False),start=True))
        wide_final=wait_sequence(client,wide_sequence['id'],lambda s:s['status']=='completed')
        assert wide_final['total_frames']==16
        report['frozen_nr_generator_crc24_passed']=True
        assert '使用帮助' in client.get('/help').text
        report['multiple_list_sizes']=[4,8]
        report['sequence_export_isolated']=True
        report['code_schema_and_docs']=True
        assert get(client,'/api/seeds?q=1234567890987654321')['items'][0]['seed']=='1234567890987654321'
        curves=get(client,'/api/plot-curves?sequences='+identity)
        assert curves and all(c['sequence_id']==identity for c in curves)
        journal=get(client,'/api/sequences/'+identity+'/events?limit=3')
        assert len(journal['items'])==3 and journal['has_more'] and journal['scanned_bytes']<=512*1024
        assert all(e['sequence_id']==identity for e in journal['items'])
        assert client.get('/sequences/'+identity+'/logs').status_code==200
        header=client.get('/api/sequences/'+identity+'/csv').headers['content-disposition']
        assert identity.rsplit('_',1)[-1] in header and 'Frozen' in header
        report['workspace_scoped_curves_seeds_logs_filenames_passed']=True
    report['passed']=True
finally:
    crash()
    for stream in logs:stream.close()
    (ROOT/f'v{__version__.replace(".","")}_release_verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    scratch.cleanup()
print(json.dumps(report))
