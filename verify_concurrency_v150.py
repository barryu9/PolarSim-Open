"""Exercise the production HTTP/worker paths in an isolated workspace-local install."""
from collections import defaultdict
import io
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
import zipfile

import httpx
import numpy as np
import psutil

from polar_sim import __version__
from polar_sim.decoder import run_chunk
from polar_sim.store import Store

ROOT = Path(__file__).resolve().parent


def response(client, path, body=None):
    r = client.get(path) if body is None else client.post(path, json=body)
    assert r.is_success, (path, r.status_code, r.text[:1000])
    return r.json()


def p95(samples):
    return round(sorted(samples)[math.ceil(.95*len(samples))-1], 1)


def run(tmp):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    env = dict(os.environ, OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', OMP_NUM_THREADS='1')
    data = tmp/'data'
    latencies = defaultdict(list)
    timers = {}
    alive = Event()
    thread = None
    errors = []
    with (tmp/'server.log').open('wb') as out, httpx.Client(base_url=url, timeout=45, trust_env=False) as client:
        proc = subprocess.Popen([sys.executable,str(ROOT/'launcher.py'),'--data',str(data),'--port',str(port)],
                  cwd=ROOT, stdin=subprocess.DEVNULL,stdout=out,stderr=out,env=env,
                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                try:
                    if response(client,'/api/health')['version']==__version__: break
                except httpx.ConnectError: pass
                assert proc.poll() is None
                time.sleep(.05)
            else: raise TimeoutError('server start')
            token=json.loads((data/'first_login.json').read_text(encoding='utf-8'))['setup_token']
            response(client,'/api/auth/setup',dict(token=token,password='TmpPolarSched!2026'))
            client.headers['X-CSRF-Token']=response(client,'/api/auth/login',dict(password='TmpPolarSched!2026'))['csrf']
            physical = response(client,'/api/system')['hardware']
            assert physical['available_cpus']>=8, '16 workers require at least 8 permitted logical CPUs'
            response(client,'/api/resources',dict(mode='process',workers=16,core_count=min(16,physical['available_cpus']),
                                                   max_active_sequences=2,scheduling='balanced'))
            code=response(client,'/api/codes/generate',dict(N=1024,payload=512,method='pw',family='polar',save=True))
            sids=[response(client,'/api/sequences',dict(name='load '+str(i+1)))['id'] for i in range(3)]
            cfg=dict(snrs=[1.25],seed='12837',min_frames=1,max_frames=1_000_000,extended_max_frames=1_000_000,
                     adaptive=False,auto_extend=False,chunk_size=240,batch_size=20)
            def add(sid,snr,start):
                return response(client,'/api/sequences/'+sid+'/tasks/batch',dict(code_ids=[code['code_hash']],list_sizes=[32,256],
                                      config=dict(cfg,snrs=[snr]),start=start))
            initial = [t for sid in sids for t in add(sid,1.25,False)]
            ids={r['id']:r['sequence_id'] for r in initial}
            # Large append-only log creates genuine concurrent backup I/O without
            # manufacturing research samples or using a real user's data.
            journal=data/'sequences'/sids[0]/'events.jsonl'
            line=(json.dumps(dict(kind='validation_fixture',message='x'*880))+'\n').encode()
            with journal.open('ab') as stream:
                for _ in range(64):stream.write(line*1024)
            for sid in sids: response(client,'/api/sequences/'+sid+'/resume',{})
            started=time.monotonic()
            def monitor():
                try:
                    with httpx.Client(base_url=url,timeout=30,cookies=client.cookies,trust_env=False) as reader:
                        while not alive.is_set():
                            for endpoint in ('/api/health','/api/system','/api/live/sequences'):
                                tick=time.monotonic()
                                response(reader,endpoint)
                                latencies[endpoint].append((time.monotonic(),(time.monotonic()-tick)*1000))
                            alive.wait(.15)
                except Exception as exc:
                    errors.append(repr(exc))
            thread=Thread(target=monitor,daemon=True);thread.start()
            peak_slots=0; peak_sequences=0; key=None; ready_case=None; overlap=[]
            backup_submit_ms=None
            late=[]
            before={}
            deadline=time.monotonic()+190
            while time.monotonic()<deadline:
                rt = response(client,'/api/system')['runtime']
                peak_slots=max(peak_slots,rt['pending'])
                peak_sequences=max(peak_sequences,len({ids[k] for k in rt['assignments'] if k in ids}))
                assert peak_sequences<=2, rt
                frames={t['id']:t['total_frames'] for sid in sids for t in response(client,'/api/live/sequences/'+sid)['tasks']}
                if not late and all(frames.get(t['id'],0)>0 for t in initial):
                    before=frames
                    late=add(sids[2],1.5,True)
                    ids.update({t['id']:sids[2] for t in late})
                    tick=time.monotonic()
                    created=response(client,'/api/backups/jobs',dict(sequence_ids=sids))
                    backup_submit_ms=round((time.monotonic()-tick)*1000,1)
                    key=created['id'];timers['backup_start']=tick
                if key and not ready_case:
                    backup=response(client,'/api/backups/jobs/'+key)
                    if backup['status'] not in ('queued','capturing','ready'):
                        overlap.append(rt['pending'])
                    assert backup['status'] not in ('failed','cancelled'),backup
                    if backup['status']=='ready':
                        ready_case=backup
                        timers['backup_end']=time.monotonic()
                if ready_case and all(frames.get(t['id'],0)>before.get(t['id'],0) for t in initial+late):
                    break
                time.sleep(.15)
            else:raise TimeoutError(('waiting for fair progress and backup',peak_slots,frames,ready_case,errors))
            wall=time.monotonic()-started
            assert peak_slots==16 and peak_sequences==2 and len(late)==2
            assert ready_case['frames']>0 and any(overlap), (ready_case,overlap)
            pause_ms=[]
            for sid in sids:
                t=time.monotonic()
                response(client,'/api/sequences/'+sid+'/pause',{})
                pause_ms.append(round(1000*(time.monotonic()-t),1))
            until=time.monotonic()+35
            while time.monotonic()<until:
                if all(response(client,'/api/live/sequences/'+sid)['sequence']['status']=='paused' for sid in sids):break
                time.sleep(.15)
            else:raise TimeoutError('draining pause')
            downloaded=client.get('/api/backups/jobs/'+key+'/download')
            assert downloaded.is_success
            with zipfile.ZipFile(io.BytesIO(downloaded.content)) as z:assert z.testzip() is None
            backup_bytes=len(downloaded.content)
            report=dict(version=__version__, source_http_service=True,N=1024,payload=512,list_sizes=[32,256],
                worker_mode='process',workers=16,maximum_concurrent_sequences=2,sequences=3,initial_points=6,late_points=2,
                peak_in_flight=peak_slots,observed_peak_concurrent_sequences=peak_sequences,
                frames_before_late_addition=before,frames_after_progress=frames,
                elapsed_including_worker_startup_s=round(wall,3),observed_committed_frames_per_s=round(sum(frames.values())/wall,2),
                pause_accept_ms=pause_ms,backup_submit_ms=backup_submit_ms,backup_duration_s=round(timers['backup_end']-timers['backup_start'],3),
                backup_prefix_frames=ready_case['frames'],backup_zip_bytes=backup_bytes,backup_observations_with_pending_workers=len([v for v in overlap if v]),
                synthetic_log_fixture_bytes=len(line)*64*1024,latency_ms={})
        finally:
            alive.set()
            if thread:thread.join(timeout=35)
            if proc.poll() is None:
                try:
                    control=json.loads((data/'local_control.json').read_text('utf8'))
                    client.post('/api/local/stop',headers={'x-local-token':control['token']}).raise_for_status()
                    proc.wait(timeout=60)
                except Exception:
                    for child in psutil.Process(proc.pid).children(recursive=True):
                        try:child.terminate(); child.wait(5)
                        except psutil.NoSuchProcess:pass
                    proc.terminate();proc.wait(timeout=15)
                    raise
    assert not errors,errors
    for path,values in latencies.items():
        during=[v for t,v in values if timers['backup_start']<=t<=timers['backup_end']]
        assert len(values)>=4 and during
        report['latency_ms'][path]=dict(n=len(values),p95=p95([v for _,v in values]),
                                        backup_n=len(during),backup_p95=p95(during),max=round(max(v for _,v in values),1))
    # Replay a committed chunk for every old and late point against the native
    # scalar task identity; all NPZ error bits, bit counts and SCL fields must match.
    store=Store(data)
    checked=0
    for task in store.tasks():
        index=task['points'][0]['next_chunk']-1
        assert index>=0
        rec=store.chunk_record(task['id'],index);meta=rec.metadata()
        expected=run_chunk(task['id'],task['codes'][0],task['config'],0,index,meta['frames'],meta.get('start_frame'))
        with np.load(io.BytesIO(rec.archive_bytes(meta)),allow_pickle=False) as archive:
            np.testing.assert_array_equal(archive['packed_errors'],expected['packed'])
            np.testing.assert_array_equal(archive['bit_errors'],expected['packed_bit_errors'])
            for name in archive['scl_errors'].dtype.names:
                np.testing.assert_array_equal(archive['scl_errors'][name],expected['scl_records'][name])
        checked+=meta['frames']
    report.update(passed=True,replayed_points=len(ids),replayed_frames=checked)
    return report


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='.v150_load_',dir=ROOT) as folder:
        report=run(Path(folder))
    path=ROOT/'v150_concurrency_verification.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report,ensure_ascii=False))
