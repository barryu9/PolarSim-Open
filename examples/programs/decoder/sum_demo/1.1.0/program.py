import numpy as np


def build_decoder(code, list_size, parameters):
    if code['K'] != 1 or code['definition'].get('repetitions') != code['N']:
        raise ValueError('This decoder requires a repetition code')
    clip = parameters['clip']

    weights=np.asarray(parameters['weights'])
    if len(weights) not in (1,code['N']):
        raise ValueError('Requires one weight or N weights')

    def evaluate(llr):
        score = (np.clip(llr,-clip,clip)*weights).sum(axis=1)
        flags = score < 0
        return flags, flags.astype(np.uint32),dict(margin=np.abs(score))

    return evaluate


def visualize(context):
    return dict(type='groups',label='软合并',label_en='Soft combining',rows=[
        dict(label='相加的 LLR',label_en='Summed LLRs',indices=list(range(context['N'])))])
