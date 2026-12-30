"""Kill real source-service maintenance child processes at two durable boundaries."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import io
import json
import os
import subprocess
import sys
import time

import numpy as np

from polar_sim import __version__,compaction
from polar_sim.compact_jobs import ACTIVE,CompactJobs
from polar_sim.decoder import run_chunk
from polar_sim.engine import Engine
from polar_sim.file_store import Store
from polar_sim.segments import SegmentCatalog

ROOT=Path(__file__).resolve().parent
COUNT=6


def write_chunk(store,task,index):
    value=run_chunk(task['id'],task['codes'][0],task['config'],0,index,8)
    store.commit(task,value)


def fixture(scratch):
    # Make authentic decoder archives and serialize the old v1.4 on-disk layout.
    store=Store(scratch/'data')
    code=store.import_codes(dict(N=32,payload=16,profile=list(range(16,32))))[0]
    sequence=store.create_sequence('crash acceptance')
    task=store.create_batch(sequence['id'],[code['code_hash']],[8],dict(snrs=[-.5],seed=73,
        adaptive=False,max_frames=128,chunk_size=8,batch_size=4),start=False)[0]
    tid=task['id']
    folder=store.task_dir(tid)/'chunks'
    for i in range(COUNT):write_chunk(store,task,i)
    baseline={}
    for i in range(COUNT):
        marker=folder/f'{tid}_{i:08d}.json'
        record=store.chunk_record(tid,i)
        marker.write_bytes(record.metadata_bytes())
        marker.with_suffix('.npz').write_bytes(record.archive_bytes())
        baseline[i]=(record.metadata_bytes(),record.archive_bytes())
    for path in folder.glob(tid+'_*.psg'):path.unlink()
    assert Store(scratch/'data').audit_task(tid,'full')['chunks']==COUNT
    (scratch/'ids.json').write_text(json.dumps([sequence['id'],tid]),encoding='utf8')
    return sequence['id'],tid,folder,baseline


def wait_job(jobs,key):
    for _ in range(3000):
        row=jobs.get(key)
        if row['status'] not in ACTIVE:return row
        time.sleep(.01)
    raise TimeoutError(str(row))


def child(scratch,phase):
    sid,tid=json.loads((scratch/'ids.json').read_text(encoding='utf8'))
    store=Store(scratch/'data')
    jobs=CompactJobs(store,Engine(store),{})
    def park():
        # The test hook runs only after actual disk writes have returned. The
        # parent calls TerminateProcess/SIGKILL; no worker cleanup is possible.
        (scratch/'kill-here').write_text(phase,encoding='utf8')
        while True:time.sleep(1)
    if phase=='stage':
        real=SegmentCatalog.append
        def append(self,*args,**kwargs):
            rec=real(self,*args,**kwargs)
            if self.folder.name==tid+'.packing' and rec.index==1:park()
            return rec
        SegmentCatalog.append=append
    else:
        real=compaction._step
        def step(done,total,progress,cancel):
            result=real(done,total,progress,cancel)
            if total==2*COUNT and done==COUNT+2 and (
                    store.task_dir(tid)/'chunks'/(tid+'.packed')/'cleanup.json').exists():
                park()
            return result
        compaction._step=step
    job=jobs.submit([sid])
    if phase=='cleanup':
        job=wait_job(jobs,job['id'])
        assert job['status']=='awaiting_confirmation'
        (scratch/'token').write_text(job['confirmation_token'],encoding='utf8')
        jobs.confirm(job['id'],job['confirmation_token'],[sid])
    while True:time.sleep(.25)


def trial(scratch,phase):
    scratch.mkdir()
    sid,tid,folder,baseline=fixture(scratch)
    with (scratch/'child.log').open('wb') as log:
        proc=subprocess.Popen([sys.executable,__file__,str(scratch),phase],stdout=log,stderr=log,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            deadline=time.monotonic()+45
            while not (scratch/'kill-here').exists():
                if proc.poll() is not None or time.monotonic()>deadline:
                    raise RuntimeError('Child missed fault boundary: '+(scratch/'child.log').read_text(errors='replace'))
                time.sleep(.01)
            old_files=list(folder.glob(tid+'_*.json'))+list(folder.glob(tid+'_*.npz'))
            before=len(old_files)
            if phase=='stage':
                assert before==2*COUNT and not (folder/(tid+'.packed')).exists()
                assert any(p.stat().st_size for p in (folder/(tid+'.packing')).glob('*.psg'))
            else:assert before==2*(COUNT-2) and (folder/(tid+'.packed')/'cleanup.json').is_file()
            proc.kill()
            proc.wait(timeout=10)
            assert proc.returncode!=0
        finally:
            if proc.poll() is None:proc.kill();proc.wait(timeout=10)
    store=Store(scratch/'data')
    jobs=CompactJobs(store,Engine(store),{})
    try:
        old,=jobs.list()
        assert old['status']=='interrupted' and old['confirmation_token'] is None
        assert store.audit_task(tid,'full')['chunks']==COUNT
        task=store.get_task(tid)
        write_chunk(store,task,COUNT)
        verified=wait_job(jobs,jobs.submit([sid])['id'])
        assert verified['status']=='awaiting_confirmation' and verified['source_files']==before
        if phase=='cleanup':
            stale=(scratch/'token').read_text(encoding='utf8')
            assert stale!=verified['confirmation_token']
            for key in (old['id'],verified['id']):
                try:jobs.confirm(key,stale,[sid])
                except ValueError:pass
                else:raise AssertionError('Stale confirmation accepted')
        assert all(p.exists() for p in old_files)
        jobs.confirm(verified['id'],verified['confirmation_token'],[sid])
        finished=wait_job(jobs,verified['id'])
        assert finished['status']=='completed' and finished['deleted_files']==before
        assert not any(p.exists() for p in old_files)
        write_chunk(store,task,COUNT+1)
    finally:jobs.close()
    final=Store(scratch/'data')
    assert final.audit_task(tid,'full')['chunks']==COUNT+2
    for i in range(COUNT+2):
        rec=final.chunk_record(tid,i)
        data=rec.archive_bytes()
        if i<COUNT:assert (rec.metadata_bytes(),data)==baseline[i]
        replay=run_chunk(tid,task['codes'][0],task['config'],0,i,8)
        with np.load(io.BytesIO(data),allow_pickle=False) as archive:
            np.testing.assert_array_equal(archive['packed_errors'],replay['packed'])
            np.testing.assert_array_equal(archive['bit_errors'],replay['packed_bit_errors'])
            assert archive['scl_errors'].tobytes()==replay['scl_records'].tobytes()
    return dict(phase=phase,process_killed=True,exit_code=proc.returncode,legacy_files_after_crash=before,
                files_deleted_after_new_confirmation=finished['deleted_files'],
                published_before_kill=phase=='cleanup',original_chunks_byte_identical=COUNT,
                replayed_fer_ber_scl_frames=(COUNT+2)*8,resumed_before_and_after_cleanup=True)


if __name__=='__main__':
    if len(sys.argv)>1:
        child(Path(sys.argv[1]),sys.argv[2])
    else:
        with TemporaryDirectory(dir=ROOT,prefix='.v160-crash-') as tmp:
            cases=[trial(Path(tmp)/phase,phase) for phase in ('stage','cleanup')]
        assert not Path(tmp).exists()
        report=dict(version=__version__,passed=True,source_service=True,frozen_executable=False,
                    platform=os.name,kill_method='subprocess.Popen.kill',
                    production_worker_and_disk_writes=True,temporal_hook_only=True,cases=cases,
                    temporary_fixtures_removed=True)
        (ROOT/'v160_crash_verification.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
        print(json.dumps(report))
