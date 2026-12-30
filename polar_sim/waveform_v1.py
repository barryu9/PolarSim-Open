"""Frozen unit-energy discrete complex-baseband blocks for signal-v1.

Frames are independent. Time index runs along the last axis. Noise variance
is E|w|² (two real components). See WAVEFORMS.en.md for all conventions.
"""
from functools import lru_cache
import math
import numpy as np


BITS = {'bpsk':1,'qpsk':2,'qam16':4,'qam64':6,'qam256':8}


@lru_cache(8)
def alphabet(modulation):
    b=BITS[modulation]
    k=max(b//2,1)
    count=1<<k
    position=np.arange(count)
    gray=position^(position>>1)
    # Most significant bit 0 maps to the positive half-axis.
    amplitude=(count-1-2*position)/math.sqrt((count**2-1)*(1 if b==1 else 2)/3)
    amps=amplitude[np.argsort(gray)]
    labels=position[:,None]>>np.arange(k-1,-1,-1)&1
    return amps,labels


def map_bits(bits,modulation):
    b=BITS[modulation]
    if b==1:
        return (1.-2.*bits).astype(np.complex128)
    amps,_=alphabet(modulation)
    pairs=bits.reshape(*bits.shape[:-1],-1,2,b//2)
    at=pairs@(1<<np.arange(b//2-1,-1,-1))
    return amps[at[...,0]]+1j*amps[at[...,1]]


def soft_bits(points,variance,modulation):
    """Gray square QAM max-log bit metrics. Positive is evidence for zero."""
    b=BITS[modulation]
    variance=np.maximum(variance,1e-14)
    if b==1:
        return 4*points.real/variance
    if b==2:
        return (2*math.sqrt(2)*np.stack((points.real,points.imag),axis=-1)/variance[...,None]).reshape(len(points),-1)
    amplitude,labels=alphabet(modulation)
    components=np.stack((points.real,points.imag),axis=-1)
    out=np.empty((*components.shape,b//2))
    for first in range(0,len(points),max(1,32768//points.shape[-1])):
        end=first+max(1,32768//points.shape[-1])
        distance=np.square(components[first:end,...,None]-amplitude)
        for j,one in enumerate(labels.T.astype(bool)):
            out[first:end,...,j]=np.min(distance[...,one],axis=-1)-np.min(distance[...,~one],axis=-1)
    return (out/variance[...,None,None]).reshape(len(points),-1)


def layout(model,n,params):
    b=BITS[params['modulation']]
    width=params.get('size',math.ceil(n/b))
    slots=params.get('slots',1)
    prefix=params.get('prefix',0)
    if prefix>width:
        raise ValueError('前缀长度不能超过每块采样数')
    groups=math.ceil(n/(b*width*slots))
    blocks=groups*slots
    symbols=blocks*width
    samples=blocks*(width+prefix)
    return dict(samples=samples,energy=float(samples),symbols=symbols,width=width,slots=slots,blocks=blocks,
                prefix=prefix,pad_bits=symbols*b-n,bits_per_symbol=b)


@lru_cache(64)
def chirp(width,c):
    return np.exp(2j*np.pi*(c*np.arange(width,dtype=np.float64)**2%1))


def transform(model,symbols,params,inverse=False):
    """Synthesis by default. OTFS serializes columns of a delay × Doppler grid."""
    if model=='single_carrier':
        return symbols
    width=params['size']
    x=symbols.reshape(len(symbols),-1,width)
    fft=np.fft.fft if inverse else np.fft.ifft
    if model=='otfs':
        grid=x.reshape(len(x),-1,params['slots'],width)
        y=fft(grid,axis=-2,norm='ortho')
    elif model=='ofdm':
        y=fft(x,norm='ortho')
    elif model=='afdm':
        c1,c2=chirp(width,params['c1']),chirp(width,params['c2'])
        if inverse:
            y=c2.conj()*fft(x*c1.conj(),norm='ortho')
        else:
            y=c1*fft(x*c2,norm='ortho')
    else:
        raise ValueError('未知内置波形')
    return y.reshape(symbols.shape)


def prefix_phase(model,params,start):
    # Chirp-periodic extension at negative time indices -start ... -1.
    if model!='afdm':
        return np.ones(start)
    n=params['size']
    return np.exp(-2j*np.pi*params['c1']*(n*n+2*n*np.arange(-start,0)))


def transmit(bits,model,params,geometry):
    reference=map_bits(bits,params['modulation'])
    x=transform(model,reference,params)
    prefix=geometry['prefix']
    if prefix:
        x=x.reshape(len(x),-1,geometry['width'])
        head=x[...,-prefix:]*prefix_phase(model,params,prefix)
        x=np.concatenate((head,x),axis=-1).reshape(len(x),-1)
    return np.ascontiguousarray(x),reference


def propagate(x,kind,params,n0,rng,scatter):
    batch,samples=x.shape
    side={}
    if kind=='iq_loopback':
        y=x.copy()
        n0=0.
    elif kind=='iq_awgn':
        y=x.copy()
    elif kind=='iq_flat':
        k=0 if params['law']=='rayleigh' else 10.**(params['k_db']/10.)
        components=scatter.normal(size=(batch,2))
        gain=(math.sqrt(k)+(components[:,0]+1j*components[:,1])/math.sqrt(2.))/math.sqrt(1+k)
        rotation=np.exp(2j*np.pi*params['offset']*np.arange(samples))
        side.update(gain=gain[:,None],rotation=rotation)
        y=x*gain[:,None]*rotation
    elif kind=='iq_echo':
        delay=params['delay']
        a=params['echo']
        rot=np.exp(2j*np.pi*params['offset']*np.arange(samples))
        y=x.copy()
        y[:,delay:]+=a*rot[delay:]*x[:,:-delay]
        y/=math.sqrt(1+a*a)
        side['echo']=params.copy()
    else:
        raise ValueError('未知 I/Q 信道')
    if n0:
        component=rng.normal(size=(batch,samples,2))*math.sqrt(n0/2)
        noise=component.view(np.complex128).reshape(batch,samples)
        y+=noise
        noise_power=np.square(np.abs(noise)).mean(axis=1)
    else:
        noise_power=np.zeros(batch)
    side['noise_variance']=n0
    return y,side,dict(noise_power=noise_power,rx_power=np.square(np.abs(y)).mean(axis=1))


@lru_cache(12)
def _inverses(model,width,blocks,prefix,delay,a,offset,c1,c2):
    # Each block is a distinct time-varying channel after CP/CPP removal.
    # Zero-forcing and exact post-transform marginal noise variances.
    cols=np.arange(width)
    wrap=np.ones(width,dtype=complex)
    params=dict(size=width,c1=c1,c2=c2)
    wrap[:delay]=prefix_phase(model,params,delay)
    times=np.arange(blocks)[:,None]*(width+prefix)+prefix+cols
    phase=np.exp(2j*np.pi*offset*times)
    # The echo has magnitude < 1. A weighted circular shift decomposes
    # into cycles. Solve the recurrence without a cubic dense inversion.
    main=np.broadcast_to(np.eye(width,dtype=complex),(blocks,width,width)).copy()
    coeff=-a*phase*wrap
    power=np.ones((blocks,width),dtype=complex)
    order=width//math.gcd(width,delay)
    for k in range(1,order):
        power*=coeff[:,(cols-(k-1)*delay)%width]
        main[:,cols,(cols-k*delay)%width]=power
    power*=coeff[:,(cols-(order-1)*delay)%width]
    inv=main*(math.sqrt(1+a*a)/(1-power))[...,None]
    basis=inv.swapaxes(1,2).reshape(-1,width)
    response=transform(model,basis,params,True) if model!='otfs' else basis
    variance=np.square(np.abs(response.reshape(blocks,width,width))).sum(axis=1)
    return inv,variance


def receive(y,side,model,params,geometry):
    n0=side['noise_variance']
    noise=np.full((len(y),1),n0,dtype=np.float64)
    if 'rotation' in side:
        y=y*side['rotation'].conj()
    if 'gain' in side:
        gain=side['gain']
        power=np.maximum(1e-24,np.square(np.abs(gain)))
        y=y*gain.conj()/power
        noise=noise/power
    w,p=geometry['width'],geometry['prefix']
    body=y.reshape(len(y),-1,w+p)[...,p:]
    if 'echo' in side:
        echo=side['echo']
        inv,variance=_inverses(model,w,geometry['blocks'],p,echo['delay'],echo['echo'],echo['offset'],
                               params.get('c1',0.),params.get('c2',0.))
        body=np.einsum('bij,fbj->fbi',inv,body)
        if model=='otfs':
            slots=geometry['slots']
            variance=np.repeat(variance.reshape(-1,slots,w).mean(axis=1),slots,axis=0)
        noise=noise*variance.reshape(1,-1)
    points=transform(model,body.reshape(len(y),-1),params,True)
    return soft_bits(points,noise,params['modulation']),points
