import numpy as np


def design(parameters):
    n = parameters['length']
    return dict(family='x_repeat', name=f'Repetition N{n}', N=n, K=1, payload=1,
                systematic_positions=[0], definition={'repetitions':n},outputs={'distance':n})


def encode(code, bits):
    return np.repeat(bits,code['N'],axis=1)


def visualize(code):
    return dict(type='groups',label='重复结构',label_en='Repetition structure',rows=[
        dict(label='原始信息',label_en='Message',indices=[0]),
        dict(label='副本',label_en='Copies',indices=list(range(1,code['N'])))])
