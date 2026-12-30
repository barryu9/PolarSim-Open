"""Exercise original-file retention and explicit deletion from a real headless browser."""
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx

from polar_sim import __version__
from polar_sim.decoder import run_chunk
from polar_sim.file_store import Store

ROOT=Path(__file__).resolve().parent
EXE=ROOT.parent/'app/PolarSim.exe'
if not EXE.exists():
    EXE=ROOT/f'release/PolarSim-v{__version__}-Portable-Windows-x64/app/PolarSim.exe'
PASSWORD='Compact-demo-password'


def run(root, frozen):
    store=Store(root/'data')
    code=store.import_codes(dict(name='恢复校验码',N=16,payload=8,profile=list(range(8,16))))[0]
    seq=store.create_sequence('网页整理验收')
    task=store.create_batch(seq['id'],[code['code_hash']],[4],
        dict(snrs=[0],seed=111,adaptive=False,max_frames=32,chunk_size=8),start=False)[0]
    task_id=task['id']
    folder=store.task_dir(task_id)/'chunks'
    # Fixture matches the previous marker + compressed archive format on disk.
    sys.path.insert(0,str(ROOT/'tests'))
    from legacy_chunks import legacy_files
    for i in range(2):
        result=run_chunk(task_id,code,task['config'],0,i,8)
        store.commit(task,result)
    legacy_files(store,task_id)
    before=store.get_task(task_id)['points'][0]
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    args=[EXE] if frozen else [sys.executable,ROOT/'launcher.py']
    with (root/'server.log').open('wb') as log, httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=20) as client:
        proc=subprocess.Popen([*args,'--data',root/'data','--port',str(port)],stdout=log,stderr=log)
        try:
            for _ in range(180):
                if proc.poll() is not None:raise RuntimeError('Test server exited')
                try:
                    if client.get('/api/health').is_success:break
                except httpx.HTTPError:pass
                time.sleep(.15)
            token=json.loads((root/'data/first_login.json').read_text('utf-8'))['setup_token']
            client.post('/api/auth/setup',json=dict(token=token,password=PASSWORD)).raise_for_status()
            csrf=client.post('/api/auth/login',json=dict(password=PASSWORD)).json()['csrf']
            client.headers['X-CSRF-Token']=csrf
            client.post('/api/resources',json=dict(mode='process',workers=1,core_count=1,max_active_sequences=1)).raise_for_status()
            run_ui=subprocess.run(['node',ROOT/'verify_compact_web_v160.cjs',str(port),str(root/'browser'),
                            seq['id'],str(folder)],capture_output=True,timeout=120)
            if run_ui.returncode:
                raise RuntimeError(run_ui.stderr.decode('utf-8',errors='replace')+'\n'+(root/'server.log').read_text('utf8',errors='replace')[-2500:])
            browser=json.loads(run_ui.stdout)
            current=client.get('/api/tasks/'+task_id).json()['points'][0]
            for field in ('frames','errors','FER','bit_errors','bit_total','scl_pruned','scl_competition','next_chunk'):
                assert current[field]==before[field], field
            client.post('/api/tasks/'+task_id+'/resume',json={}).raise_for_status()
            for _ in range(180):
                t=client.get('/api/tasks/'+task_id).json()
                if t['status']=='completed':break
                assert t['status']!='failed',t.get('error')
                time.sleep(.15)
            assert t['status']=='completed' and t['total_frames']==32
            return dict(browser=browser,original_frames=before['frames'],resumed_frames=t['total_frames'])
        finally:
            if proc.poll() is None:
                try:
                    local=json.loads((root/'data/local_control.json').read_text('utf-8'))
                    client.post('/api/local/stop',headers={'x-local-token':local['token']}).raise_for_status()
                    proc.wait(timeout=15)
                finally:
                    if proc.poll() is None:proc.terminate();proc.wait(timeout=10)


if __name__=='__main__':
    frozen='--source' not in sys.argv
    with TemporaryDirectory(dir=ROOT,prefix='.v160-browser-') as scratch:
        report=run(Path(scratch),frozen)
    report.update(version=__version__,passed=True,fixtures_removed=True)
    if frozen:
        report['executable_sha256']=hashlib.sha256(EXE.read_bytes()).hexdigest()
        (ROOT/('v'+__version__.replace('.','')+'_browser_verification.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n','utf8')
    print(json.dumps(report))
