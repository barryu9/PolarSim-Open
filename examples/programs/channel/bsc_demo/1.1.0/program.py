import numpy as np


def channel(context, parameters):
    p = parameters['p']
    # Each channel call has its own deterministic stream.
    seed = [context[k] for k in ('seed','snr_index','chunk','offset')]
    rng = np.random.default_rng(seed)
    flip = rng.random((context['count'],context['N'])) < p
    magnitude = np.log((1-p)/p) / (2*context['rate'])
    flips=flip.sum(axis=1)
    return np.where(flip,-magnitude,magnitude),dict(flips=flips,clean=flips==0)


def visualize(context):
    p=context['parameters']['p']
    diagram=f'<p><strong>0</strong> → 0 ({1-p:.4g}) · 1 ({p:.4g})</p><p><strong>1</strong> → 1 ({1-p:.4g}) · 0 ({p:.4g})</p>'
    return dict(type='html',html='<h3>二元对称信道</h3>'+diagram,
                html_en='<h3>Binary symmetric channel</h3>'+diagram)
