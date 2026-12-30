"""Single-worker native throughput; current source adapter and unchanged kernels."""
from pathlib import Path
import hashlib,json,statistics,time
import numpy as np,psutil
from polar_sim import __version__
from polar_sim.decoder import run_chunk,worker_init
from polar_sim.generator import generate
from polar_sim.model import normalize_config
from polar_sim.fading_v1 import FadingStream,SAMPLER_SHA256

ROOT=Path(__file__).resolve().parent;EXE=ROOT/f'release/PolarSim-v{__version__}-Portable-Windows-x64/app/PolarSim.exe'
worker_init(None)
code=generate(dict(N=1024,payload=512,method='ga',design_snr_db=2))
models=[dict(model='awgn'),dict(model='rayleigh'),dict(model='rician',K_dB=10),dict(model='shadowed_rician',K_dB=10,m=2),dict(model='nakagami',m=2)]
report=dict(version=__version__,passed=False,executable_sha256=hashlib.sha256(EXE.read_bytes()).hexdigest(),sampler_sha256=SAMPLER_SHA256,
    mode='single-worker source adapter with the same bundled native binaries',N=1024,payload=512,EbN0_dB=2,
    host_logical_cpus=psutil.cpu_count(),host_cpu_load_start=psutil.cpu_percent(interval=1),decoding=[],sampling=[])
for L,count in [(32,128),(256,32)]:
    for model in models:
        cfg=normalize_config(dict(snrs=[2],seed='724',list_size=L,chunk_size=count,batch_size=count,channel=model),[code])
        run_chunk('warm',code,cfg,0,999,2)
        elapsed=[];errors=0
        for chunk in range(3):
            result=run_chunk('benchmark',code,cfg,0,chunk,count);elapsed.append(result['seconds']);errors+=result['errors']
        report['decoding'].append(dict(L=L,model=model['model'],fading='frame',frames_per_repeat=count,repeats=3,
            median_frames_per_second=count/statistics.median(elapsed),seconds=elapsed,FER=errors/(count*3)))
for fading in ('frame','symbol'):
    for model in models:
        cfg=normalize_config(dict(snrs=[2],channel=dict(model,**({} if model['model']=='awgn' else dict(fading=fading)))),[code])
        elapsed=[]
        for chunk in range(4):
            before=time.perf_counter()
            if cfg.get('channel'):
                llr=FadingStream(724,0,chunk).llr(cfg['channel'],2048,1024,.5,10**.2)
            else:
                z=np.random.default_rng(724+chunk).normal(size=(2048,1024));llr=2*10**.2*(1+z/np.sqrt(10**.2))
            elapsed.append(time.perf_counter()-before);assert llr.shape==(2048,1024) and np.all(np.isfinite(llr))
        report['sampling'].append(dict(model=model['model'],fading=fading,median_frames_per_second=2048/statistics.median(elapsed)))
report['host_cpu_load_end']=psutil.cpu_percent(interval=1);report['passed']=True
(ROOT/'v130_benchmark.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps(report),flush=True)
