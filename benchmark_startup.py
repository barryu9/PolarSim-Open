"""Isolated synthetic committed history: time recovery I/O, not decoder throughput."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib,json,sys,time
from polar_sim import __version__
from polar_sim.store import Store
from polar_sim.generator import generate
from polar_sim.decoder import run_chunk

ROOT=Path(__file__).resolve().parent
def fixture(root,count=10000):
    # This benchmark measures the legacy loose-file format in a synthetic store.
    sys.path.insert(0,str(ROOT/'tests'))
    try:
        from legacy_chunks import legacy_files
    finally:
        sys.path.pop(0)
    store=Store(root);code=store.import_codes(generate(dict(N=16,payload=8)))[0]
    seq=store.create_sequence('启动性能测试 · 合成历史');frames=5000
    task=store.create_batch(seq['id'],[code['code_hash']],[4],dict(snrs=[-2],seed='73',adaptive=False,
        min_frames=8,max_frames=count*frames+8,extended_max_frames=count*frames+8,auto_extend=False,chunk_size=frames,batch_size=32),start=False)[0]
    store.commit(task,run_chunk(task['id'],code,task['config'],0,0,frames))
    legacy_files(store,task['id'])
    first=store.chunk_marker(task['id'],code['code_hash'],0,0);template=json.loads(first.read_text(encoding='utf-8'));archive=first.with_suffix('.npz').read_bytes()
    for i in range(1,count):
        marker=store.chunk_marker(task['id'],code['code_hash'],0,i)
        marker.with_suffix('.npz').write_bytes(archive)
        marker.write_text(json.dumps(dict(template,chunk=i)),encoding='utf-8')
    p=store.get_task(task['id'])['points'][0];p=dict(p,**{k:v*count for k,v in p.items() if k in ('frames','errors','seconds','bit_errors','ber_frames','bit_total') or k.startswith('scl_') and isinstance(v,int) and not isinstance(v,bool)})
    p['next_chunk']=count;store.update_task(task['id'],points=[p]);return store,task['id']

if __name__=='__main__':
    with TemporaryDirectory(dir=ROOT, prefix='.v121_benchmark-') as scratch:
        data=Path(scratch)
        store,identity=fixture(data)
        before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in store.task_dir(identity).joinpath('chunks').iterdir()}
        report=dict(version=__version__,passed=False,fixture='synthetic replicated valid chunks; I/O benchmark only',
            root=str(data),chunks=10000,represented_frames=50000000)
        start=time.perf_counter();cold=Store(data);cold.tasks();report['structure_seconds']=time.perf_counter()-start
        for name,mode in [('first_incremental','fast'),('cached_incremental','fast'),('full','full')]:
            start=time.perf_counter();result=Store(data).audit_task(identity,mode);report[name]=dict(seconds=time.perf_counter()-start,**result)
            print(json.dumps({name:report[name]}),flush=True)
        report['immutable_chunks']=all(hashlib.sha256(p.read_bytes()).hexdigest()==h for p,h in before.items())
        assert report['immutable_chunks'] and report['first_incremental']['archives_checked']==2 and report['cached_incremental']['reused']==9998
        report['passed']=True
        (ROOT/'v121_benchmark.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
