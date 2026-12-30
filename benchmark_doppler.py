"""Comparable actual N1024 native throughput, in this process only."""
from pathlib import Path
import hashlib,json,statistics,time
import psutil,numpy as np
from polar_sim import __version__
from polar_sim.decoder import run_chunk,worker_init
from polar_sim.generator import generate
from polar_sim.model import normalize_config
from polar_sim.fading_v2 import ChannelStream,SAMPLER_SHA256

ROOT=Path(__file__).resolve().parent;EXE=ROOT/f'release/PolarSim-v{__version__}-Portable-Windows-x64/app/PolarSim.exe'
worker_init(None);code=generate(dict(N=1024,payload=512,method='ga',design_snr_db=2))
channels=[dict(model='awgn'),dict(model='awgn',modulation='qpsk'),
    dict(model='rayleigh',fading='doppler',modulation='bpsk'),
    dict(model='rayleigh',fading='doppler',modulation='qpsk'),
    dict(model='shadowed_rician',K_dB=10,m=2,fading='doppler',modulation='qpsk'),
    dict(model='nakagami',m=2,fading='doppler',modulation='qpsk')]
report=dict(version=__version__,passed=False,executable_sha256=hashlib.sha256(EXE.read_bytes()).hexdigest(),sampler_v2_sha256=SAMPLER_SHA256,
    mode='single-worker source adapter with bundled unchanged native binaries',N=1024,payload=512,EbN0_dB=2,
    host_cpu_load_start=psutil.cpu_percent(interval=1),decoding=[],sampling=[])
for L,count in [(32,128),(256,32)]:
    for channel in channels:
        cfg=normalize_config(dict(snrs=[2],seed='724',list_size=L,chunk_size=count,batch_size=count,channel=channel),[code])
        run_chunk('warm',code,cfg,0,0,2,0);elapsed=[]
        for i in range(3):elapsed.append(run_chunk('benchmark',code,cfg,0,i,count,i*count)['seconds'])
        report['decoding'].append(dict(L=L,channel=cfg.get('channel'),frames_per_repeat=count,repeats=3,median_frames_per_second=count/statistics.median(elapsed)))
        if L==32 and cfg.get('channel',{}).get('sampler')=='flat_coherent_iq_v2':
            elapsed=[]
            for i in range(3):
                before=time.perf_counter();a=ChannelStream(724,0,i*256).llr(cfg['channel'],256,1024,.5,10**.2)
                elapsed.append(time.perf_counter()-before);assert a.shape==(256,1024) and np.isfinite(a).all()
            report['sampling'].append(dict(channel=cfg['channel'],median_frames_per_second=256/statistics.median(elapsed)))
report.update(passed=True,host_cpu_load_end=psutil.cpu_percent(interval=1))
(ROOT/'v140_benchmark.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');print(json.dumps(report))
