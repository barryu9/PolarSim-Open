"""Reproducible, in-process admission smoke benchmark for trusted programs."""

from __future__ import annotations

import math
import os
from statistics import median
from time import perf_counter_ns

import numpy as np

from . import programs
from .measurements import Measurements


def _rate_check(kind,reference,observed,n):
    """A same-process relative requirement plus an absolute slow-call limit."""
    default=dict(channel=.08,decoder=.05,design=.05,encoder=.05,waveform=.08)[kind]
    try:
        ratio=float(os.environ.get(f'POLARSIM_MIN_{kind.upper()}_RATIO',default))
    except ValueError as exc:
        raise ValueError('性能门槛应为有限正数') from exc
    if not math.isfinite(ratio) or not default<=ratio<=100:
        raise ValueError(f'性能门槛范围为 {default}～100')
    floor=1.0 if kind=='design' else 200000/(32+n) if kind=='channel' else 10000/(32+n)
    required=max(reference*ratio,floor)
    if observed<required:
        raise ValueError(f'批处理速度未达标。{kind} 实测 {observed:.2f}/s，参考 {reference:.2f}/s，'
                         f'最低 {required:.2f}/s。请向量化处理整批输入并在构建时缓存常量')
    return dict(reference_per_second=reference,measured_per_second=observed,required_per_second=required,
                relative=observed/reference,minimum_fraction=ratio,absolute_floor=floor)


def _elapsed(fn,times):
    start=perf_counter_ns()
    for _ in range(times):fn()
    return max(1,perf_counter_ns()-start)/times


def _measure(fn,reference,kind,n,count,ref_name):
    # The calibration call warms caches. Accumulate enough clock ticks for
    # small NumPy kernels and interleave the two programs to limit drift.
    loops=[]
    for f in (fn,reference):
        warm=_elapsed(f,1)
        if warm<300000:
            warm=median((warm,_elapsed(f,2),_elapsed(f,2)))
        # NumPy repeat and similar small kernels run in microseconds. A short
        # probe can otherwise measure a scheduler time slice instead of work.
        target=2500000 if kind=='encoder' else 900000
        loops.append(max(1,min(512,int(target/warm))))
    elapsed=[[],[]]
    for i in range(11):
        for which in ((0,1) if i%2==0 else (1,0)):
            elapsed[which].append(_elapsed((fn,reference)[which],loops[which]))
        if i==4:
            # Extend only short, noisy probes, keeping all observations. Never
            # select the faster run or change either admission threshold.
            noisy=any(median(abs(v-median(x)) for v in x)>.12*median(x) for x in elapsed)
            if not noisy or max(map(median,elapsed))>5000000:break
    actual,control=[count*1e9/median(x) for x in elapsed]
    return dict(N=n,batch_size=count,rounds=len(elapsed[0]),iterations=loops,
                reference=ref_name,unit='designs/s' if kind=='design' else 'frames/s',
                **_rate_check(kind,control,actual,n))


def run(item,code,config=None):
    from .generator import generate
    from .decoder import SclFast
    kind=item['kind']
    n=code['N']
    # A native Polar reference uses a bounded power of two.
    m=max(16,min(2048,1<<(n-1).bit_length()))
    count=min(256,max(4,65536//n))
    if kind=='design':
        from copy import deepcopy
        from .model import normalize_code
        module=programs._entry(kind,item['id'],item['version'],item['sha256'],str(programs.directory()))
        opts=programs.parameters(item,{})
        def design():
            return normalize_code(module.design(deepcopy(opts)))
        def reference():
            return generate(dict(N=m,payload=m//2,method='pw'))
        perf=_measure(design,reference,kind,n,1,f'PW N={m}')
        if code['family'].startswith('x_') and hasattr(module,'encode'):
            from .matrix_code import encode_message
            bits=np.random.default_rng(173).integers(0,2,(count,code['K']),dtype=np.uint8)
            words=encode_message(code,bits.copy())
            if not np.array_equal(words[:3],encode_message(code,bits[:3].copy())):
                raise ValueError('编码器不支持一致的非整批输入')
            def encode():
                return module.encode(deepcopy(code),bits)
            def repeat():
                return np.repeat(bits[:,0:1],n,axis=1)
            perf['encoder']=_measure(encode,repeat,'encoder',n,count,'repeat first bit')
        return perf
    if kind=='waveform' or item.get('interface')=='iq-v1':
        return _iq_gate(item,code,config)
    if kind=='channel':
        obs=Measurements(config,count)
        draw=programs.channel_batches(config,code,0,2,18,obs)
        def sample():return draw(0,count)
        full=sample().copy()
        saved={k:v.copy() for k,v in obs.arrays.items()}
        for partial in (count,1,3,count-1):
            if (not np.array_equal(draw(0,partial),full[:partial]) or
                    any(not np.array_equal(obs.arrays[k][:partial],v[:partial]) for k,v in saved.items())):
                raise ValueError('信道输出在相同起点的完整批次和尾批前缀不一致')
        native=programs.channel_batches(dict(config,channel=None),code,0,2,18)
        return _measure(sample,lambda:native(0,count),kind,n,count,'AWGN float64')
    decoder=programs.PluginDecoder(config,code)
    inputs=np.random.default_rng(127).normal(size=(count,n))
    inputs.setflags(write=False)
    obs=Measurements(config,count)
    def trial():return decoder.statistics(inputs,obs)
    flags,bits=[v.copy() for v in trial()]
    saved={k:v.copy() for k,v in obs.arrays.items()}
    for partial in (count,1,3,count-1):
        f,b=decoder.statistics(inputs[:partial],obs)
        if (not np.array_equal(f,flags[:partial]) or not np.array_equal(b,bits[:partial])
                or any(not np.array_equal(obs.arrays[k][:partial],v[:partial]) for k,v in saved.items())):
            raise ValueError('译码器输出在整批和尾批输入下不一致')
    native=SclFast(generate(dict(N=m,payload=m//2,method='pw')),1)
    data=np.random.default_rng(128).normal(size=(count,m))
    return _measure(trial,lambda:native.diagnostics(data),kind,n,count,f'SCL L=1 N={m}')


def _iq_gate(item,code,config):
    from .signal_chain_v1 import build_sampler
    from .model import normalize_config
    count=256
    kind=item['kind']
    obs=Measurements(config,count)
    trace={}
    sampler=build_sampler(config,code,0,2,512,obs,trace)
    values=sampler(0,count)
    first={key:trace[key].copy() for key in ('source','bits','tx','rx','llr')}
    saved={k:v.copy() for k,v in obs.arrays.items()}
    if kind=='waveform':
        if (values<0).any() or np.any(np.abs(first['llr'])<1e-12):
            raise ValueError('无噪声波形收发回环必须逐比特还原随机消息')
        energy=np.square(np.abs(first['tx'])).sum(axis=1).mean()
        if not .8<=energy/config['channel']['geometry']['energy']<=1.2:
            raise ValueError('实测平均能量与 layout 声明相差超过 20%')
    for partial in (count,1,3,count-1):
        sampler(0,partial)
        if (any(not np.array_equal(trace[k],v[:partial]) for k,v in first.items()) or
                any(not np.array_equal(obs.arrays[k][:partial],v[:partial]) for k,v in saved.items())):
            raise ValueError('收发程序必须精确重放整批及最后不足整批的样本和输出前缀')
    reference=normalize_config(dict(decoder='hard_bits',list_size=1,snrs=[1],chunk_size=count,batch_size=count,
        waveform=dict(model='single_carrier'),channel=dict(model='iq_awgn' if kind=='channel' else 'iq_loopback')),[code])
    base=build_sampler(reference,code,0,2,512,Measurements(reference,count))
    return _measure(lambda:sampler(0,count),lambda:base(0,count),kind,code['N'],count,'Uncoded QPSK I/Q chain')
