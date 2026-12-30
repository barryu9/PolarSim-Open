"""Minimal independent I/Q waveform. All operations cover a frame batch."""
import numpy as np


def layout(n, params):
    return dict(samples=n, energy=float(n))


def transmit(bits, ctx, params):
    return (1.-2.*bits).astype(np.complex128)


def receive(samples, side, ctx, params):
    gain=side.get('gain',1)*side.get('rotation',1)
    aligned=np.conj(gain)*samples
    llr=4.*aligned.real/max(side['noise_variance'],1e-14)
    return llr,dict(swing=np.max(np.abs(samples.real),axis=1))


def visualize(ctx):
    return '<strong>BPSK</strong><p>0 → +1 · 1 → −1</p><p>Complex I/Q → Re(h* y) → LLR</p>'
