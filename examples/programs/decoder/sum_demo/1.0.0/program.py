import numpy as np


def build_decoder(code, list_size, parameters):
    if code['K'] != 1 or code['definition'].get('repetitions') != code['N']:
        raise ValueError('This decoder requires a repetition code')
    clip = parameters['clip']

    def evaluate(llr):
        flags = np.clip(llr,-clip,clip).sum(axis=1) < 0
        return flags, flags.astype(np.uint32)
    return evaluate
