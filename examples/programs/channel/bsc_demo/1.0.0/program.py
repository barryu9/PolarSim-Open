import numpy as np


def channel(context, parameters):
    p = parameters['p']
    # Each channel call has its own deterministic stream.
    seed = [context[k] for k in ('seed','snr_index','chunk','offset')]
    rng = np.random.default_rng(seed)
    flip = rng.random((context['count'],context['N'])) < p
    magnitude = np.log((1-p)/p) / (2*context['rate'])
    return np.where(flip,-magnitude,magnitude)
