"""Test compaction of a 50M-frame legacy prefix using synthetic sample evidence."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import io
import json
import time

import numpy as np

from polar_sim import __version__
from polar_sim.compaction import compact_task, delete_originals
from polar_sim.file_store import Store


def run(directory):
    store=Store(directory)
    code=store.import_codes(dict(N=16,payload=8,profile=list(range(8,16))))[0]
    seq=store.create_sequence('整理规模验收')
    count, frames=10000,5000
    task=store.create_batch(seq['id'],[code['code_hash']],[4],
            dict(snrs=[0],adaptive=False,max_frames=count*frames,chunk_size=frames),start=False)[0]
    tid=task['id']
    folder=store.task_dir(tid)/'chunks'
    folder.mkdir(parents=True,exist_ok=True)
    stream=io.BytesIO()
    bits=np.zeros(frames//8,dtype=np.uint8)
    bits[0]=1
    np.savez_compressed(stream,frames=frames,packed_errors=bits)
    payload=stream.getvalue()
    meta=dict(frames=frames,errors=1,seconds=0,task_id=tid,code_hash=code['code_hash'],
              snr_index=0,stage='initial',sampling_hash=task['document']['sampling_hash'],
              archive_sha256=sha256(payload).hexdigest(),kernel_sha256=task['document']['kernel_sha256'])
    for i in range(count):
        marker=folder/f'{tid}_{i:08d}.json'
        marker.with_suffix('.npz').write_bytes(payload)
        marker.write_bytes((json.dumps(dict(meta,chunk=i),indent=2)+'\n').encode('utf-8-sig'))
    store.audit_task(tid,'full')
    before=store.get_task(tid)['points'][0]
    assert before['frames']==count*frames and before['errors']==count
    start=time.monotonic()
    prepared=compact_task(store,tid)
    prepare_s=time.monotonic()-start
    assert prepared['verified'] and prepared['files']==count*2 and prepared['segments']==40
    segment_files=list((folder/(tid+'.packed')).glob('*.psg'))
    assert len(segment_files)==prepared['segments']
    assert len(list(folder.glob('*.json')))==len(list(folder.glob('*.npz')))==count
    start=time.monotonic()
    cleaned=delete_originals(store,tid,prepared['receipt_id'])
    assert cleaned['deleted_files']==prepared['files']
    cleanup_s=time.monotonic()-start
    reloaded=Store(directory)
    reloaded.audit_task(tid,'full')
    after=reloaded.get_task(tid)['points'][0]
    for key in ('frames','errors','FER','BER','next_chunk','confidence_sequence'):
        assert before[key]==after[key],key
    assert after['BER'] is None and 'scl_frames' not in after
    assert not list(folder.glob('*.json')) and not list(folder.glob('*.npz'))
    return dict(version=__version__, passed=True, fixture='Synthetic old FER-only JSON/NPZ files; storage exercise.',
                frames=after['frames'], frame_errors=after['errors'], logical_chunks=count,
                originals_before_confirmation=count*2, segments=len(segment_files),
                originals_after_confirmation=0, unknown_BER_preserved=True,
                prepare_seconds=round(prepare_s,2),cleanup_seconds=round(cleanup_s,2))


if __name__=='__main__':
    root=Path(__file__).resolve().parent
    with TemporaryDirectory(dir=root,prefix='.v160-scale-') as scratch:
        result=run(Path(scratch))
    result['fixtures_removed']=not Path(scratch).exists()
    (root/'v160_scale_verification.json').write_text(json.dumps(result,indent=2)+'\n','utf8')
    print(json.dumps(result))
