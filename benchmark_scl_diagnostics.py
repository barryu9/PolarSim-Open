"""Same observations, alternating timings, no real simulation data access."""
from pathlib import Path
import hashlib,json,statistics,time
import numpy as np
import psutil
from polar_sim import __version__
from polar_sim.decoder import SclFast
from polar_sim.generator import generate

root=Path(__file__).resolve().parent
process=psutil.Process();allowed=process.cpu_affinity();process.cpu_affinity([allowed[-1]])
cases=[]
for L,snr in [(32,2.),(128,2.),(256,2.),(32,0.)]:
    code=generate(dict(N=1024,payload=512,method='ga',design_snr_db=2))
    d=SclFast(code,L);rho=10**(snr/10)
    frames=128
    llr=2*rho*(1+np.random.default_rng(948712).normal(size=(frames,1024))/np.sqrt(rho))
    old=d.statistics(llr);new=d.diagnostics(llr)
    assert np.array_equal(old[0],new[0]) and np.array_equal(old[1],new[1])
    times={'statistics':[],'diagnostics':[]}
    for trial in range(6):
        order=('statistics','diagnostics') if trial%2==0 else ('diagnostics','statistics')
        for name in order:
            started=time.perf_counter();getattr(d,name)(llr);times[name].append(time.perf_counter()-started)
    median={name:statistics.median(values) for name,values in times.items()}
    cases.append(dict(N=1024,payload=512,L=L,EbN0_dB=snr,frames=frames,errors=int(old[0].sum()),
        seconds=median,old_fps=frames/median['statistics'],new_fps=frames/median['diagnostics'],
        overhead_percent=(median['diagnostics']/median['statistics']-1)*100,
        fer_ber_bit_exact=True,timing_samples=times))
    print(json.dumps(cases[-1]),flush=True)
report=dict(version=__version__,passed=True,cpu=allowed[-1],scope='single-worker C++ decoding, same observations; excludes RNG, storage and web overhead',cases=cases,
            source_sha256=hashlib.sha256((root/'polar_sim/native/scl_diagnostics_cpp.cpp').read_bytes()).hexdigest())
(root/'v120_benchmark.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
