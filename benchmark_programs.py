"""Measure steady-state chunk work. No scheduler, user data, network or real imports."""
import os
for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[key]='1'

import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import tempfile
from time import perf_counter
from polar_sim import __version__
from polar_sim.decoder import run_chunk
from polar_sim.generator import generate
from polar_sim.measurements import finalize
from polar_sim.model import normalize_config
from polar_sim.program_import import install

ROOT=Path(__file__).resolve().parent


def series(code,config):
    result=sha256()
    count=config['chunk_size']
    duration=0
    for i in range(4):
        started=perf_counter()
        value=run_chunk('benchmark',code,config,0,i,count,count*i)
        finalize(value)
        duration+=perf_counter()-started
        for field in ['packed','packed_bit_errors','scl_records']:
            if field in value:result.update(value[field].tobytes())
    return (4*count)/duration,result.hexdigest()


def measure(repeats):
    admission={}
    for path in sorted((ROOT/'examples/programs').glob('*/*/*/manifest.json')):
        report=install(path.parent,verify_in_process=True)
        admission[report['program']]=report['performance']
    config=dict(seed=724,snrs=[2.0],batch_size=1024,chunk_size=4096,adaptive=False,max_frames=16384)
    cases={}
    native=generate(dict(N=128,payload=64,method='ga'))
    for timing in [False,True]:
        case='scl_timed' if timing else 'scl'
        cases[case]=(native,normalize_config(dict(config,list_size=4,timing=timing),[native]))
    for case,version,timing in [('plugin','1.0.0',False),('outputs','1.1.0',False),('timed_outputs','1.1.0',True)]:
        code=generate(dict(design='repeat_demo',design_version=version,parameters=dict(length=7)))
        cfg=dict(config,list_size=1,decoder='sum_demo',decoder_version=version,timing=timing,
                 channel=dict(model='bsc_demo',version=version,parameters=dict(p=.25)))
        cases[case]=(code,normalize_config(cfg,[code]))
    samples={name:[] for name in cases}
    expected={}
    for i in range(repeats+1):
        for name in list(cases)[::(-1 if i%2 else 1)]:
            rate,digest=series(*cases[name])
            family='native' if name.startswith('scl') else 'plugins'
            if expected.setdefault(family,digest)!=digest:
                raise ValueError('Frame-level mismatch: '+name)
            if i:samples[name].append(rate)
    rates={name:median(values) for name,values in samples.items()}
    return dict(passed=True,version=__version__,repeats=repeats,admission=admission,frames_per_trial=16384,
                batch=1024,chunk=4096,scope='single worker compute, validation and reduction, excluding persistence',
                reference={'native':'GA N128 K64 L4 AWGN','plugins':'repetition 7/1 BSC p=.25 L1'},
                sample_sha256=expected,identical_raw_frames=True,medians_fps=rates,trials_fps=samples,
                timing_over_native=rates['scl_timed']/rates['scl'],
                typed_over_plugin=rates['outputs']/rates['plugin'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeats',type=int,choices=range(1,21),default=5)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(dir=ROOT,prefix='.tmp-programs-') as folder:
        os.environ['POLARSIM_PROGRAM_DIR']=folder
        result=measure(args.repeats)
    print(json.dumps(result))
