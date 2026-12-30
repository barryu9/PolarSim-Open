"""Exercise 50M synthetic frame flags, storage only, inside a disposable directory."""
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import time
import zipfile

import numpy as np

from polar_sim import __version__
from polar_sim.backup_service import capture, pack, restore
from polar_sim.file_store import Store
from polar_sim.scl_diagnostics import RECORD_DTYPE, summarize
from polar_sim.segments import SegmentCatalog

ROOT = Path(__file__).resolve().parent
COUNT, FRAMES = 10_000, 5_000


def run(directory):
    store = Store(directory / 'source')
    code = store.import_codes(dict(N=1024,payload=512,profile=list(range(512,1024))))[0]
    sequence = store.create_sequence('Synthetic storage acceptance')
    task = store.create_batch(sequence['id'], [code['code_hash']], [32],
                              dict(snrs=[2], adaptive=False, max_frames=COUNT*FRAMES,
                                   chunk_size=FRAMES), start=False)[0]
    identity = task['id']
    folder = store.task_dir(identity) / 'chunks'
    catalog = SegmentCatalog(folder, identity)
    old_stream, new_stream = io.BytesIO(), io.BytesIO()
    flags = np.zeros(FRAMES // 8, dtype=np.uint8)
    errors = np.zeros(FRAMES, dtype=np.uint32)
    records = np.empty(0, dtype=RECORD_DTYPE)
    np.savez_compressed(old_stream, frames=FRAMES, packed_errors=flags)
    np.savez_compressed(new_stream, frames=FRAMES, packed_errors=flags,
                        bit_errors=errors, scl_errors=records)
    old_bytes, new_bytes = old_stream.getvalue(), new_stream.getvalue()
    old_hash, new_hash = (hashlib.sha256(x).hexdigest() for x in (old_bytes,new_bytes))
    old_meta = dict(task_id=identity,code_hash=code['code_hash'],snr_index=0,frames=FRAMES,
                    errors=0,seconds=0,stage='initial',sampling_hash=task['document']['sampling_hash'],
                    kernel_sha256=task['document']['kernel_sha256'],archive_sha256=old_hash)
    new_meta = dict(old_meta,archive_sha256=new_hash,bit_errors=0,ber_frames=FRAMES,
                    bit_total=FRAMES*512,scl_diagnostics_version=1,**summarize(records,FRAMES))

    times = {}
    start = time.monotonic()
    for index in range(COUNT):
        metadata, data = (old_meta,old_bytes) if index == 0 else (new_meta,new_bytes)
        catalog.append(index,dict(metadata,chunk=index),data)
        if index % 2500 == 2499:print(f'{index+1} logical chunks durable',flush=True)
    times['append'] = time.monotonic()-start
    physical = list(folder.iterdir())
    assert len(physical)==40 and all(p.suffix=='.psg' for p in physical)
    assert store.get_task(identity)['total_frames']==0
    hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in physical}
    store = Store(directory/'source')
    start = time.monotonic(); full = store.audit_task(identity,'full')
    times['full_rebuild'] = time.monotonic()-start
    print('full verification rebuilt counters',flush=True)
    start = time.monotonic(); fast = Store(directory/'source').audit_task(identity,'fast')
    times['warm_fast'] = time.monotonic()-start
    assert full['archives_checked']==COUNT and fast['reused']==COUNT-2 and fast['archives_checked']==2
    def validate(view, task_id):
        t = view.get_task(task_id); p = t['points'][0]
        assert p['frames']==COUNT*FRAMES and p['next_chunk']==COUNT
        assert p['errors']==p['FER']==p['bit_errors']==p['BER']==0
        assert p['ber_frames']==p['scl_frames']==(COUNT-1)*FRAMES
        assert not p['scl_complete'] and not p['ber_complete']
        assert 0<p['confidence_sequence'][1]<1
        first, last = view.chunk_record(task_id,0),view.chunk_record(task_id,COUNT-1)
        assert 'scl_frames' not in first.metadata() and 'bit_errors' not in first.metadata()
        assert first.archive_bytes()==old_bytes and last.archive_bytes()==new_bytes
        row=next(csv.DictReader(io.StringIO(view.csv_bytes([t]).decode('utf-8-sig'))))
        assert float(row['BER'])==0 and int(row['ber_frames'])==p['ber_frames']
        legacy=t.copy(); legacy['points']=[dict(p,BER=None,ber_complete=False)]
        for field in ('bit_errors','ber_frames','bit_total'):legacy['points'][0].pop(field,None)
        assert next(csv.DictReader(io.StringIO(view.csv_bytes([legacy]).decode('utf-8-sig'))))['BER']==''
        return dict(frames=p['frames'],errors=p['errors'],fer=p['FER'],ber=p['BER'],
                    ber_frames=p['ber_frames'],scl_frames=p['scl_frames'],fer_upper=p['confidence_sequence'][1])
    stats=validate(store,identity)
    start=time.monotonic(); archive=pack(store,*capture(store,[sequence['id']])[:2])
    times['backup']=time.monotonic()-start
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        manifest=json.loads(z.read('backup_manifest.json'))
        assert manifest['schema_version']==2 and manifest['files_count']>=40
    destination=Store(directory/'restored')
    print('restoring backup',flush=True)
    start=time.monotonic(); result=restore(destination,archive)
    times['restore_including_two_full_verifications']=time.monotonic()-start
    restored=result['restored'][0]['tasks'][0]['id']
    assert validate(destination,restored)==stats
    for name,digest in hashes.items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==digest
        target=destination.task_dir(restored)/'chunks'/name.replace(identity,restored,1)
        assert hashlib.sha256(target.read_bytes()).hexdigest()==digest
    return dict(version=__version__,passed=True,fixture='Synthetic all-zero FER flags, N=1024 payload=512; no Monte Carlo decoding.',
                write_path='10,000 SegmentCatalog.append calls, each fsync; Store.full verification rebuilds all point counters.',
                chunk_frames=FRAMES,logical_chunks=COUNT,physical_segments=len(physical),
                raw_segment_bytes=sum(p.stat().st_size for p in physical),packed_zip_bytes=archive.stat().st_size,
                backup_parts=len(manifest['parts']),old_coverage_missing_in_first_chunk=True,restore_sha256_all_segments=True,
                immutable_source_sha256_all_segments=True,stats=stats,full=full,fast=fast,elapsed_host_seconds=times)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=ROOT,prefix='.v150-scale-') as scratch:
        result=run(Path(scratch))
    result['fixtures_removed']=not Path(scratch).exists()
    assert result['fixtures_removed']
    (ROOT/'v150_scale_verification.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result),flush=True)
