"""Third-party complex channel example with a per-frame output."""
import numpy as np


def propagate(samples, ctx, params):
    streams=[ctx['seed'],ctx['snr_index'],ctx['frame_start'],711]
    rng=np.random.default_rng(np.random.SeedSequence(streams))
    n0=ctx['noise_variance']*params['scale']
    components=rng.normal(size=(*samples.shape,2))*np.sqrt(n0/2.)
    noise=components.view(np.complex128).reshape(samples.shape)
    return samples+noise,dict(noise_variance=n0),dict(noise=np.mean(np.abs(noise)**2,axis=1))


def visualize(ctx):
    return '<strong>I/Q</strong><p>y = x + w</p><p>Complex white noise</p>'
