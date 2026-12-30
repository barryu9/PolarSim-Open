"""Exercise the released installer and two generations of real Windows sample storage."""
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
import uuid
import zipfile

import httpx
import numpy as np

from polar_sim import __version__
from polar_sim.decoder import run_chunk
from polar_sim.store import Store
from polar_sim.scl_diagnostics import COUNTERS

ROOT = Path(__file__).resolve().parent
RELEASE = ROOT / 'release'
POWERSHELL = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def hashes(root):
    return {p.relative_to(root).as_posix():digest(p) for p in root.rglob('*') if p.is_file()}


def bundle(version):
    return RELEASE / f'PolarSim-v{version}-Portable-Windows-x64'


def api(client, route, body=None):
    response = client.get(route) if body is None else client.post(route,json=body)
    assert response.is_success, (route,response.text[:1500])
    return response.json()


def wait_for(fn, predicate, timeout=90):
    deadline = time.monotonic()+timeout
    while time.monotonic()<deadline:
        value = fn()
        assert value.get('status') not in ('failed','cancelled','interrupted'), value
        if predicate(value):
            return value
        time.sleep(.15)
    raise AssertionError(f'timed out, last state {value}')


def export_records(client, identity):
    response = client.get('/api/tasks/'+identity+'/export',params={'scope':'all'})
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        result=[]
        names=sorted(n for n in z.namelist() if n.startswith('chunks/') and n.endswith('.npz'))
        for name in names:
            metadata=z.read(name[:-4]+'.json')
            result.append((json.loads(metadata),hashlib.sha256(z.read(name)).hexdigest()))
    return result


def run(base, wait_build):
    archive14=Path(str(bundle('1.4.0'))+'.zip')
    with zipfile.ZipFile(archive14) as z:
        z.extractall(base)
    install=next(base.glob('*/Install.ps1')).parent
    data=install/'data'
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
    url=f'http://127.0.0.1:{port}'
    password='portable-fixture-'+uuid.uuid4().hex

    def ps(script,*args):
        cmd=[str(POWERSHELL),'-NoProfile','-ExecutionPolicy','Bypass','-File',str(script),*map(str,args)]
        completed=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240)
        assert completed.returncode==0,(script.name,completed.stdout.decode(errors='replace')[-2000:])

    def stop():
        ps(install/'SafeStop.ps1','-NoPause')

    @contextmanager
    def login():
        with httpx.Client(base_url=url,timeout=90) as client:
            client.headers['X-CSRF-Token']=api(client,'/api/auth/login',{'password':password})['csrf']
            yield client

    def upgrade(version):
        src=bundle(version);archive=Path(str(src)+'.zip')
        before=hashes(data)
        ps(src/'Install.ps1','-UpgradeZip',archive,'-TargetDirectory',install,'-NoStart')
        assert hashes(data)==before,'installer modified data'
        assert digest(install/'app/PolarSim.exe')==digest(src/'app/PolarSim.exe')
        ps(install/'SafeStart.ps1','-NoBrowser')
        with login() as client:
            assert api(client,'/api/health')['version']==version

    def finish(client, identities, count, append=True):
        for tid in identities:
            if append:
                api(client,'/api/tasks/'+tid+'/budget',{'budget':{'max_frames':count}})
        def task(tid):
            return wait_for(lambda:api(client,'/api/tasks/'+tid),lambda t:t['status']=='completed' and t['total_frames']==count)
        return [task(tid) for tid in identities]

    def backup(client,sid):
        req=client.post('/api/backups/sequences',json={'sequence_ids':[sid]})
        req.raise_for_status()
        resp=client.post('/api/backups/restore',content=req.content,headers={'Content-Type':'application/zip'})
        assert resp.is_success, resp.text
        return resp.json()['restored'][0]['tasks']

    try:
        ps(install/'Install.ps1','-NoStart','-Port',port)
        ps(install/'SafeStart.ps1','-NoBrowser')
        with httpx.Client(base_url=url) as client:
            token=json.loads((data/'first_login.json').read_text('utf-8'))['setup_token']
            api(client,'/api/auth/setup',{'token':token,'password':password})
        with login() as client:
            api(client,'/api/resources',dict(mode='process',workers=2,core_count=2,max_active_sequences=2))
            code=api(client,'/api/codes/generate',dict(N=32,payload=13,crc=dict(width=3,polynomial='0xb'),
                family='pac',systematic=True,bit_reversal=True,save=True))
            sid=api(client,'/api/sequences',{'name':'Historical mixed chunks'})['id']
            untouched=api(client,'/api/sequences',{'name':'Unselected control'})['id']
            def create(seq):
                return api(client,'/api/sequences/'+seq+'/tasks/batch',dict(code_ids=[code['code_hash']],
                    list_sizes=[8],channels=[dict(model='awgn'),dict(model='rayleigh',modulation='qpsk',
                        fading='doppler',episode_frames=7)],config=dict(snrs=[0],seed='73',adaptive=False,
                        max_frames=64,chunk_size=8,batch_size=3),start=True))
            ids=[t['id'] for t in create(sid)]
            controls=[t['id'] for t in create(untouched)]
            tasks=finish(client,ids,64,False)
            finish(client,controls,64,False)
        stop()
        groups={t['id']:data/t['relative_folder']/'chunks' for t in tasks}
        loose_files={p:digest(p) for tid,folder in groups.items() for p in folder.glob(tid+'_*')}
        control_hashes=hashes(data/'sequences'/untouched)
        assert len(loose_files)==32
        upgrade('1.5.0')
        with login() as client:
            finish(client,ids,96)
            evidence={tid:export_records(client,tid) for tid in ids}
        stop()
        for p,sha in loose_files.items():assert digest(p)==sha
        suffix={p:p.read_bytes() for tid,folder in groups.items() for p in folder.glob(tid+'_*.psg')}
        assert len(suffix)==2
        print('1.4 loose and 1.5 mixed-prefix fixtures ready',flush=True)
        if wait_build:
            deadline=time.monotonic()+wait_build
            while time.monotonic()<deadline and not Path(str(bundle(__version__))+'.zip.sha256').exists():
                time.sleep(1)
        upgrade(__version__)
        with login() as client:
            submitted=api(client,'/api/compactions/jobs',{'sequence_ids':[sid]})
            route='/api/compactions/jobs/'+submitted['id']
            audited=wait_for(lambda:api(client,route),lambda j:j['status']=='awaiting_confirmation')
            assert audited['confirmation_token']
            assert all(digest(p)==h for p,h in loose_files.items())
            for tid in ids:
                assert export_records(client,tid)==evidence[tid]
            copied=backup(client,sid)
            for t in copied:
                assert export_records(client,t['id'])==evidence[t['restored_from_task_id']]
            bad=client.post(route+'/delete-originals',json={'confirmation_token':'not-approved','sequence_ids':[sid]})
            assert bad.status_code in (400,403,409,422) and all(p.is_file() for p in loose_files)
            # Service restart with both representations must keep the confirmation pending.
        stop()
        ps(install/'SafeStart.ps1','-NoBrowser')
        with login() as client:
            audited=api(client,route)
            assert audited['status']=='awaiting_confirmation'
            assert all(digest(p)==h for p,h in loose_files.items())
            # Continue with originals retained, then prune only the confirmed historical prefix.
            finish(client,ids,120)
            before_delete={tid:export_records(client,tid) for tid in ids}
            assert all(before_delete[tid][:12]==evidence[tid] for tid in ids)
            api(client,route+'/delete-originals',{'sequence_ids':[sid],'confirmation_token':audited['confirmation_token']})
            wait_for(lambda:api(client,route),lambda j:j['status']=='completed')
            assert all(not p.exists() for p in loose_files)
            for tid in ids:assert export_records(client,tid)==before_delete[tid]
            copied=backup(client,sid)
            second_sid=copied[0]['sequence_id']
            for t in copied:assert export_records(client,t['id'])==before_delete[t['restored_from_task_id']]
            assert all((data/t['relative_folder']/'chunks').is_dir() for t in copied)
            repeated=backup(client,second_sid)
            for t in repeated: assert len(export_records(client,t['id']))==15
        stop()
        ps(install/'SafeStart.ps1','-NoBrowser')
        with login() as client:
            after=finish(client,ids,160)
        stop()
        store=Store(data)
        for t in after:
            assert store.audit_task(t['id'],'full')['chunks']==20
            assert t['document']['sampling_hash']==next(v['document']['sampling_hash'] for v in tasks if v['id']==t['id'])
            for i in range(20):
                record=store.chunk_record(t['id'],i)
                meta=record.metadata()
                ref=run_chunk(t['id'],t['codes'][0],t['config'],0,i,8,i*8)
                with np.load(io.BytesIO(record.archive_bytes()),allow_pickle=False) as arrays:
                    np.testing.assert_array_equal(arrays['packed_errors'],ref['packed'])
                    np.testing.assert_array_equal(arrays['bit_errors'],ref['packed_bit_errors'])
                    assert arrays['scl_errors'].tobytes()==ref['scl_records'].tobytes()
                assert all(meta[key]==ref[key] for key in COUNTERS)
        assert all(p.read_bytes().startswith(original) for p,original in suffix.items())
        for path,h in control_hashes.items():
            if '/chunks/' in path or path.endswith('/code.json'):
                assert digest(data/'sequences'/untouched/path)==h
        return dict(passed=True,version=__version__,upgrade_chain=['1.4.0','1.5.0',__version__],
                    executable_sha256=digest(install/'app/PolarSim.exe'),selected_tasks=len(ids),
                    unselected_tasks=len(controls),original_files_removed=len(loose_files),
                    retained_originals_verified=True,continued_with_originals_retained=True,
                    invalid_confirmation_rejected=True,confirmed_prefix_only_removed=True,
                    resumed_after_restart_with_originals_deleted=True,old_new_suffix_bytes_unchanged=True,
                    exported_sample_equivalence=True,backup_restore_before_and_after_deletion=True,
                    repeated_restore_preserves_counters=True,final_chunks_replayed=40,final_frames_replayed=320)
    finally:
        if (data/'local_control.json').exists():stop()


if __name__=='__main__':
    import argparse
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--wait-build',type=int,default=0,metavar='SECONDS')
    wait_build=args.parse_args().wait_build
    assert __version__!='1.5.0','set the current build version before running'
    with TemporaryDirectory(dir=ROOT,prefix='.v160-portable-') as scratch:
        result=run(Path(scratch),wait_build)
    result['fixtures_removed']=not Path(scratch).exists()
    (ROOT/'v160_upgrade_verification.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result),flush=True)
