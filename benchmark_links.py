"""Measure real batched transceiver paths with repeatable messages and noise."""
import os
for key in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
    os.environ[key]='1'

import argparse
from hashlib import sha256
import json
from statistics import median
from time import perf_counter

import psutil
from polar_sim import __version__
from polar_sim.decoder import run_chunk, worker_init
from polar_sim.measurements import finalize
from polar_sim.model import normalize_config
from polar_sim.pairing import stream_key
from polar_sim.signal_chain_v1 import uncoded


def trial(config, code):
    checksum=sha256()
    total=errors=0
    start=perf_counter()
    for i in range(config['max_frames']//config['chunk_size']):
        r=run_chunk('bench', code, config, 0, i, config['chunk_size'])
        finalize(r)
        total+=r['frames']
        errors+=r['bit_errors']
        checksum.update(r['packed_bit_errors'].tobytes())
    elapsed=perf_counter()-start
    return total/elapsed, errors, checksum.hexdigest()


def measure(repeats):
    worker_init(None)
    proc=psutil.Process()
    cpu=None
    if hasattr(proc,'cpu_affinity'):
        cpu=proc.cpu_affinity()[0]
        proc.cpu_affinity([cpu])
    code=uncoded(256)
    base=dict(snrs=[2.], seed='724', list_size=1, decoder='hard_bits', adaptive=False,
              max_frames=4096, batch_size=128, chunk_size=1024)
    rows=[]
    for mod in ('qpsk','qam16'):
        cases={}
        for name in ('single_carrier','ofdm','otfs','afdm'):
            cfg=normalize_config(dict(base,channel=dict(model='iq_awgn'),
                waveform=dict(model=name,parameters=dict(modulation=mod))),[code])
            if name in ('otfs','afdm'):
                assert stream_key(cfg)==stream_key(cases['ofdm'])
            cases[name]=cfg
        rates={name:[] for name in cases}
        expected={}
        for i in range(repeats+1):
            for name in list(cases)[::(-1 if i%2 else 1)]:
                rate,errors,checksum=trial(cases[name],code)
                if expected.setdefault(name,(errors,checksum))!=(errors,checksum):
                    raise ValueError('Non-reproducible run: '+name)
                if i:rates[name].append(rate)
        for name,cfg in cases.items():
            geom=cfg['channel']['geometry']
            errors,checksum=expected[name]
            rows.append(dict(model=name,modulation=mod,samples=geom['samples'],energy=geom['energy'],
                             bit_errors=errors,bit_total=base['max_frames']*code['N'],frame_sha256=checksum,
                             median_fps=round(median(rates[name]),2),trials_fps=rates[name]))
    return dict(passed=True,version=__version__,repeats=repeats,cpu=cpu,config=base,N=code['N'],
                scope='Uncoded I/Q AWGN, one worker. Includes mapping, propagation, receiver, hard decisions and output reduction. '
                      'Excludes storage and scheduling. One untimed warmup. OFDM, OTFS and AFDM share streams within each constellation. '
                      'Single carrier has no prefix and uses fewer samples.',rows=rows)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeats',type=int,choices=range(1,21),default=5)
    print(json.dumps(measure(parser.parse_args().repeats),indent=2))
