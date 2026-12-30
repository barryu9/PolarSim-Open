"""Signal-v1 program descriptors, validation and deterministic batch composition."""
from copy import deepcopy
import hashlib
from pathlib import Path
import time
import numpy as np

from . import waveform_v1 as dsp
from . import signal_codec_v1 as codec
from .model import digest,integer
from . import programs


SAMPLER='iq_chain_v1'
VERSION='1.0.0'
SOURCES=('signal_chain_v1.py','signal_codec_v1.py','waveform_v1.py')
SHA=digest([hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest() for name in SOURCES])
WAVEFORMS={
    'single_carrier':('Single carrier','单载波复基带，无前缀。','Single-carrier complex baseband without a prefix.'),
    'ofdm':('OFDM','正交归一 IFFT 与 FFT，每块添加循环前缀。','Orthonormal IFFT and FFT with a cyclic prefix per block.'),
    'otfs':('OTFS','矩形脉冲，延迟 × 多普勒栅格，每个时隙加循环前缀。','Rectangular pulses, delay × Doppler grid and per-slot cyclic prefixes.'),
    'afdm':('AFDM','双啁啾离散仿射傅里叶变换及啁啾周期前缀。','Two-chirp discrete affine Fourier transform with a chirp-periodic prefix.')
}
CHANNELS={
    'iq_awgn':('I/Q · AWGN','复加性白高斯噪声。','Complex additive white Gaussian noise.'),
    'iq_loopback':('I/Q · Loopback','无噪声直通，跳过物理信道。','Noiseless loopback bypasses propagation.'),
    'iq_flat':('I/Q · Flat fading','独立帧平坦衰落，可叠加固定频偏。完美信道状态信息。','Flat fading per independent frame, optional carrier offset and perfect CSI.'),
    'iq_echo':('I/Q · Two paths','直达与单条延迟、频移路径，按帧复位。已知信道，时域迫零均衡。','Direct plus delayed, frequency-shifted echo. Perfect CSI and time-domain zero forcing.')
}


def builtin_entries():
    entries={}
    field=programs.parameter
    def metric(key,zh,en,unit='',**kw):
        return dict(key=key,type='number',reduce='mean',label=zh,label_en=en,unit=unit,**kw)
    def add(kind,identity,labels,params,outputs,**kw):
        name,zh,en=labels
        spec=dict(kind=kind,id=identity,name=name,version=VERSION,api=1,builtin=True,batch='numpy-v1',
                  parameters=params,outputs=outputs,readme={'zh-CN':zh,'en':en},
                  sha256=digest([kind,identity,VERSION,SHA]),**kw)
        entries[kind,identity]=spec
    for name,labels in WAVEFORMS.items():
        params=[field('modulation','星座映射','Constellation','qpsk',choices=list(dsp.BITS))]
        if name!='single_carrier':
            params+=[field('size','子载波 / 延迟格数','Block size / delay bins',16,2,4096),
                     field('prefix','前缀采样数','Prefix samples',2,0,4096)]
        if name=='otfs':
            params+=[field('slots','多普勒格数','Doppler bins',4,2,256)]
        if name=='afdm':
            params+=[field('c1','时域啁啾 c₁','Time chirp c₁',.03125,-1,1),
                     field('c2','仿射域啁啾 c₂','Affine chirp c₂',.0037,-1,1)]
        outputs=[metric('papr_db','逐帧峰均功率比均值','Mean frame PAPR','dB'),
                 metric('evm_pct','均方根误差矢量幅度','RMS error vector magnitude','%'),
                 metric('pre_ber','译码前比特错误率','Pre-decoder BER'),
                 metric('ser','符号错误率（含填充）','Symbol error rate incl. padding'),
                 metric('tx_samples','每帧发送采样数','Transmitted samples per frame','samples')]
        outputs[1]['reduce']='rms'
        extra=(' 按帧批处理。星座平均能量为 1，随机填充至完整块，Eb 包含填充和前缀开销。',
               ' Batched frames. Unit mean symbol energy. Random filler completes blocks. Eb includes prefix and filler.')
        add('waveform',name,(labels[0],labels[1]+extra[0],labels[2]+extra[1]),params,outputs)
    for name,labels in CHANNELS.items():
        params=[]
        if name=='iq_flat':
            params=[field('law','衰落分布','Fading law','rayleigh',choices=['rayleigh','rician']),
                    field('k_db','莱斯因子 (dB)','Rician K (dB)',5.,-60,60,when={'law':'rician'})]
        if name=='iq_echo':
            params=[field('delay','回波延迟（采样）','Echo delay (samples)',1,1,256),
                    field('echo','回波 / 直达幅度','Echo / direct amplitude',.4,0.,.95)]
        if name in ('iq_flat','iq_echo'):
            params.append(field('offset','归一化频偏（周/采样）','Frequency offset (cycles/sample)',0.,-.5,.5))
        add('channel',name,labels,params,
            [metric('noise_power','每采样噪声功率','Noise power per sample'),
             metric('rx_power','每采样接收功率','Received power per sample')],interface='iq-v1')
    add('decoder','hard_bits',('No FEC · Bit decisions','跳过纠错译码。比较发送比特和逐比特判决。','Bypass FEC. Compare hard decisions to the transmitted bits.'),
        [],[],max_list_size=1,families=['x_uncoded'],bypass=True)
    return entries


def uncoded(n):
    from .model import normalize_code
    n=integer(n,'source_bits',2,16384)
    return normalize_code(dict(family='x_uncoded',name=f'Raw bits · {n}',N=n,K=n,payload=n,
        definition={'source':'independent_uniform_v1'},created_at='2026-01-01T00:00:00Z'))


def raw_frame(code):
    return code.get('family')=='x_uncoded'


def _resolve(kind,raw):
    if not isinstance(raw,dict) or set(raw)-{'model','version','parameters','sha256'}:
        raise ValueError(f'{kind} 只允许 model、version、parameters 和 sha256')
    spec=programs.resolve(kind,raw.get('model'),raw.get('version'))
    if raw.get('sha256',spec['sha256'])!=spec['sha256']:
        raise ValueError('收发程序版本指纹已变化')
    opts=programs.parameters(spec,raw.get('parameters',{}))
    if spec['id']=='iq_flat' and opts['law']!='rician':
        opts['k_db']=5.
    return spec,dict(model=spec['id'],version=spec['version'],sha256=spec['sha256'],parameters=opts)


def _module(spec):
    return programs._module(spec['kind'],spec['id'],spec['version'],spec['sha256'],str(programs.directory()))


def geometry(spec,n,params):
    if spec['builtin']:
        result=dsp.layout(spec['id'],n,params)
    else:
        try:
            result=_module(spec).layout(n,deepcopy(params))
        except Exception as exc:
            raise ValueError('波形 layout 失败：'+str(exc)[:160]) from exc
        if not isinstance(result,dict) or set(result)!={'samples','energy'}:
            raise ValueError('layout 需要返回 samples 和 energy')
    e=result.get('energy')
    if type(e) not in (float,int) or not 1e-9<=e<=1e9:
        raise ValueError('每帧预期总能量应在 1e-9～1e9')
    if type(result.get('samples')) is not int or not 1<=result['samples']<=min(65536,16*n+512):
        raise ValueError('波形帧过长，请减少块宽、时隙或前缀')
    return result


def combine(raw_channel,waveform,n):
    wave,w=_resolve('waveform',waveform)
    source,c=_resolve('channel',raw_channel if raw_channel is not None else {'model':'iq_awgn'})
    if source.get('interface')!='iq-v1':
        raise ValueError('波形收发需要 I/Q 信道，不能使用直接输出 LLR 的信道')
    shape=geometry(wave,n,w['parameters'])
    if c['model']=='iq_echo':
        if not wave['builtin'] or c['parameters']['delay']>shape['prefix']:
            raise ValueError('双径信道需要内置分块波形，且前缀必须覆盖回波延迟')
        if shape['width']>256 or shape['width']**2*shape['blocks']>262144:
            raise ValueError('双径时域迫零需要块长 ≤ 256 且块数 × 块长² ≤ 262144')
    return dict(**c,sampler=SAMPLER,sampler_sha256=SHA,waveform=w,geometry=shape)


def normalize(raw,n,archived=False):
    if (set(raw)!={'model','version','parameters','sha256','sampler','sampler_sha256','waveform','geometry'}
            or not isinstance(raw.get('waveform'),dict) or not isinstance(raw.get('geometry'),dict)):
        raise ValueError('I/Q 链路快照不完整')
    for item in (raw,raw['waveform']):
        if (not isinstance(item.get('model'),str) or not isinstance(item.get('version'),str)
                or not isinstance(item.get('parameters'),dict) or not programs.HASH.fullmatch(str(item.get('sha256','')))):
            raise ValueError('I/Q 程序引用缺失')
    if not archived:
        c={k:raw[k] for k in ('model','version','parameters','sha256')}
        if raw!=combine(c,raw['waveform'],n):
            raise ValueError('I/Q 采样器或波形几何参数与固定版本不符')
    return raw


def check_code(config,code):
    if raw_frame(code):
        if config['decoder']!='hard_bits' or code['code_hash']!=uncoded(code['N'])['code_hash']:
            raise ValueError('未编码数据只支持直接比特判决')
    elif code['family'].startswith('x_'):
        spec=code.get('metadata',{}).get('design',{})
        program=programs.resolve('design',spec.get('id'),spec.get('version'))
        if (programs.pin(program)!=spec or not hasattr(_module(program),'encode') or code['payload']!=code['K']):
            raise ValueError('外部码须提供兼容批编码接口且 payload = K')
        if config['decoder']!='hard_bits' and not program.get('linear'):
            raise ValueError('外部设计器须声明 linear，才能使用线性码的译码误差统计')
    if code.get('systematic') and code['family'] in ('polar','pac','polar_subcode') and code['K']>2048:
        raise ValueError('波形实验的系统极化码映射 K 上限为 2048，可改用非系统码')


def check_batch(config):
    ch=config['channel']
    if max(config['N'],ch['geometry']['samples'])*min(config['batch_size'],config['max_frames'])>2097152:
        raise ValueError('波形批量过大，请将每批比特和复采样数分别限制在 2097152 以内')


def bit_width(code,config):
    return code['N'] if config['decoder']=='hard_bits' else code['payload']


def _finite(values,dtype,shape,label):
    a=np.asarray(values)
    if a.dtype!=dtype or a.shape!=shape or not np.isfinite(a).all():
        raise ValueError(f'{label} 需要有限的 {np.dtype(dtype)} 数组，形状 {shape}')
    return np.ascontiguousarray(a)


def _propagate(module,x,ctx,params):
    x.flags.writeable=False
    values=module.propagate(x,deepcopy(ctx),deepcopy(params))
    if not isinstance(values,tuple) or len(values)!=3:
        raise ValueError('propagate 应返回 received、side、outputs')
    received,side,outputs=values
    received=_finite(received,np.complex128,x.shape,'received')
    if not isinstance(side,dict) or set(side)-{'gain','noise_variance'}:
        raise ValueError('I/Q 信道 side 只允许 gain 和 noise_variance')
    if type(side.get('noise_variance')) not in (float,int) or not 0<=side['noise_variance']<=1e18:
        raise ValueError('噪声方差无效')
    if 'gain' in side:
        gain=_finite(side['gain'],np.complex128,(len(x),1),'gain')
        if np.any(np.abs(gain)<1e-12):
            raise ValueError('增益过小，无法均衡')
    return received,side,outputs


def _receive(module,y,side,ctx,params):
    y.flags.writeable=False
    values=module.receive(y,deepcopy(side),deepcopy(ctx),deepcopy(params))
    if not isinstance(values,tuple) or len(values)!=2:
        raise ValueError('receive 应返回 llr、outputs')
    return _finite(values[0],np.float64,(len(y),ctx['N']),'llr'),values[1]


def _record(observations,config,kind,offset,count,values):
    schema=config.get('outputs',{}).get(kind,{})
    if observations is not None:
        observations.record(kind,offset,count,values)
    else:
        from .measurements import validate_values
        validate_values(kind,schema,values,count)


def build_sampler(config,code,index,chunk,absolute,observations=None,trace=None):
    """Build once per chunk and transfer only arrays between batch operations."""
    channel=config['channel']
    wave=channel['waveform']
    shape=channel['geometry']
    cparams,wparams=channel['parameters'],wave['parameters']
    wave_spec=programs.resolve('waveform',wave['model'],wave['version'])
    ch_spec=programs.resolve('channel',channel['model'],channel['version'])
    wlib=None if wave_spec['builtin'] else _module(wave_spec)
    clib=None if ch_spec['builtin'] else _module(ch_spec)
    n=code['N']
    payload=code['payload']
    eb=config['snrs'][index]
    n0=shape['energy']/payload/10**(eb/10)
    seed=int(config['seed'])
    domain=config.get('rng_snr_index',index)
    encode=codec.build(code)
    timing=config.get('timing')
    def draw(offset,count):
        if count*max(n,shape['samples'])>2097152:
            raise ValueError('批量超出 I/Q 内存上限')
        def random(which):
            return np.random.default_rng(np.random.SeedSequence([seed,domain,absolute+offset,0x50534951,which]))
        ctx=dict(N=n,payload=payload,ebn0_db=eb,noise_variance=n0,count=count,
                 snr_index=domain,frame_start=absolute+offset,samples=shape['samples'])
        message=codec.random_bits(random(0),count,payload)
        bits=encode(message)
        if bits.shape!=(count,n) or bits.dtype!=np.uint8:
            raise ValueError('编码输出与帧尺寸不匹配')
        if timing:start=time.perf_counter_ns()
        if wlib is None:
            pad=shape['pad_bits']
            full=np.column_stack((bits,codec.random_bits(random(1),count,pad))) if pad else bits
            x,ref=dsp.transmit(full,wave['model'],wparams,shape)
        else:
            values=wlib.transmit(bits.copy(),deepcopy(ctx),deepcopy(wparams))
            x=_finite(values,np.complex128,(count,shape['samples']),'transmit')
        if timing:sent=time.perf_counter_ns()
        if clib is None:
            y,side,cvalues=dsp.propagate(x,channel['model'],cparams,n0,random(2),random(3))
        else:
            y,side,cvalues=_propagate(clib,x,dict(ctx,seed=seed,chunk=chunk,offset=offset),cparams)
        if timing:received=time.perf_counter_ns()
        if wlib is None:
            metrics,estimated=dsp.receive(y,side,wave['model'],wparams,shape)
            llr=metrics[:,:n]
            wrong=(metrics<0)!=full
            power=np.square(np.abs(x))
            mean=np.maximum(1e-30,power.mean(axis=1))
            wvalues=dict(papr_db=10*np.log10(np.maximum(power.max(axis=1)/mean,1.)),
                         evm_pct=100*np.sqrt(np.mean(np.square(np.abs(estimated-ref)),axis=1)),
                         pre_ber=wrong[:,:n].mean(axis=1),
                         ser=wrong.reshape(count,-1,shape['bits_per_symbol']).any(axis=2).mean(axis=1),
                         tx_samples=np.full(count,x.shape[1]))
        else:
            llr,wvalues=_receive(wlib,y,side,ctx,wparams)
        if timing:
            draw.waveform_ns=sent-start+time.perf_counter_ns()-received
            draw.channel_ns=received-sent
        _record(observations,config,'channel',offset,count,cvalues)
        _record(observations,config,'waveform',offset,count,wvalues)
        if trace is not None:
            trace.update(tx=x,rx=y,bits=bits,source=message,llr=llr,noise_variance=side['noise_variance'],
                         wave_outputs=wvalues,channel_outputs=cvalues)
            if wlib is None:trace.update(reference=ref,estimated=estimated)
        # Linear-code symmetry translates the actual transmitted word into
        # error coordinates. Existing decoders use LLR / (2R) internally.
        if config['decoder']=='hard_bits':
            # A hard-decision tie is assigned to bit zero, including for ones.
            return np.where((llr<0)!=bits,-1.,1.)
        centered=llr*(1.-2.*bits)
        return np.ascontiguousarray(centered*(n/(2*payload)))
    return draw
