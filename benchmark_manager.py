"""Reproducible paired baseline. Use only a trusted git checkout and a fresh scratch directory."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parent


def measure(source, root, repeat):
    sys.path.insert(0, str(source))
    from polar_sim import __version__
    from polar_sim.store import Store
    from polar_sim.generator import generate
    from polar_sim.decoder import run_chunk, worker_init
    from polar_sim.backup_service import pack, capture
    import psutil
    worker_init(None)
    proc = psutil.Process()
    if hasattr(proc, 'cpu_affinity'):
        proc.cpu_affinity([proc.cpu_affinity()[0]])
    data = Store(root)
    code = generate(dict(N=128, payload=64, method='ga', design_snr_db=2))
    data.import_codes(code)
    group = data.create_sequence('Synthetic storage test')
    config = dict(snrs=[i*.125 for i in range(24)], adaptive=False, max_frames=65536,
                  seed='724', batch_size=64, chunk_size=256)
    begin = time.perf_counter()
    tasks = data.create_batch(group['id'], [code['code_hash']], [4, 8], config, start=False)
    create_time = time.perf_counter()-begin
    if hasattr(data, 'progress_index'):
        data.progress_index.start()
    task = tasks[16]
    identity = task['id']
    run_chunk(identity, code, task['config'], 0, 50, 256)
    compute, write, hashes = [], [], hashlib.sha256()
    for i in range(24):
        start = time.perf_counter()
        result = run_chunk(identity, code, task['config'], 0, i, 256, i*256)
        compute.append(time.perf_counter()-start)
        start = time.perf_counter()
        data.commit(task, result)
        write.append(time.perf_counter()-start)
        hashes.update(result['packed'].tobytes())
        hashes.update(result['packed_bit_errors'].tobytes())
        hashes.update(result['scl_records'].tobytes())
    data.status(identity, 'paused')
    if hasattr(data, 'progress_index'):
        data.progress_index.close()
    backup = pack(data, capture(data, [group['id']])[0])
    result = dict(repeat=repeat, version=__version__, fingerprint=hashes.hexdigest(),
                  cpu=proc.cpu_affinity()[0] if hasattr(proc,'cpu_affinity') else None,
                  create_ms=1000*create_time, median_commit_ms=1000*statistics.median(write),
                  compute_fps=6144/sum(compute), compute_and_commit_fps=6144/(sum(compute)+sum(write)),
                  backup_bytes=backup.stat().st_size,
                  raw_bytes=sum(p.stat().st_size for p in (data.task_dir(identity)/'chunks').iterdir()))
    if hasattr(data, 'progress_index'):
        from polar_sim.frame_archive import archive_task, restore_task
        for mode in ('compressed','statistics'):
            row = archive_task(data, identity, mode)
            result[mode+'_bytes'] = row['archive']['stored_bytes']
            restore_task(data, identity)
            assert data.audit_task(identity)['chunks'] == 24
    return result


def compare(temp, baseline, repeats):
    # Restrict extraction to the trusted tagged baseline. Never write into an installed copy.
    before = temp/'prior'
    data = subprocess.check_output(['git','archive','--format=zip',baseline,'polar_sim','provenance.json'],cwd=ROOT)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            if name.endswith(('.py','.pyd','.json')) and (name.startswith('polar_sim/') or name=='provenance.json'):
                assert (before/name).resolve().is_relative_to(before)
                z.extract(name,before)
    native = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (before/'polar_sim').glob('*.pyd')}
    assert len(native)==4 and all(hashlib.sha256((ROOT/'polar_sim'/n).read_bytes()).hexdigest()==v for n,v in native.items())
    measurements = {'baseline': [], 'current': []}
    for i in range(repeats):
        for key in (list(measurements) if i%2==0 else list(reversed(measurements))):
            source = before if key=='baseline' else ROOT
            out = subprocess.check_output([sys.executable, '-B', __file__, '--child', str(source),
                                           str(temp/(key+str(i))), str(i)],cwd=ROOT)
            measurements[key].append(json.loads(out))
    assert len({entry['fingerprint'] for rows in measurements.values() for entry in rows}) == 1
    summary={}
    for name, rows in measurements.items():
        summary[name]={key:round(statistics.median(r[key] for r in rows),4) for key,v in rows[0].items()
                       if type(v) in (float,int) and key not in ('cpu','repeat')}
    return dict(passed=True, conditions='1 worker pinned to one logical CPU, one warm-up, N128 K64 GA, AWGN 2 dB, '
                'SCL L4, seed 724, 24 x 256 frames, batch 64, 48 tasks per group. Timed separately. '
                'compute_and_commit_fps excludes web and scheduling. Backup includes all tasks.',
                baseline=baseline, python=sys.version, binaries=native, medians=summary, measurements=measurements)


if __name__=='__main__':
    if sys.argv[1:2]==['--child']:
        print(json.dumps(measure(Path(sys.argv[2]),Path(sys.argv[3]),int(sys.argv[4]))))
    else:
        parser=argparse.ArgumentParser()
        parser.add_argument('--repeats',default=5,type=int,choices=range(1,21))
        parser.add_argument('--baseline',default='v1.7.0',choices=['v1.7.0'])
        args=parser.parse_args()
        with tempfile.TemporaryDirectory(dir=ROOT,prefix='.tmp-throughput-') as folder:
            print(json.dumps(compare(Path(folder),args.baseline,args.repeats),indent=2))
