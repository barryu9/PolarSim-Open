"""Frozen batched payload generation, linear encoding and bit reference conventions."""
from functools import lru_cache
import numpy as np


@lru_cache(64)
def crc_map(length,width,polynomial):
    # Coefficients of x^(K-1-i) modulo the generator, most significant bit first.
    remainder=1
    weights=[]
    for i in range(length+width):
        if i>=width:
            weights.append(remainder)
        remainder<<=1
        if remainder>>width:
            remainder^=polynomial
    return (np.array(weights[::-1],dtype=np.uint64)[:,None] >>
            np.arange(width-1,-1,-1,dtype=np.uint64)&1).astype(np.uint8)


def append_crc(payload,crc):
    if not crc:
        return payload
    check=crc_map(payload.shape[1],crc['width'],int(crc['polynomial'],0))
    return np.column_stack((payload,(payload@check)&1))


def _ldpc(code):
    from .linear_codes import _basis
    # Eliminate rows, operating on the whole frame batch per pivot.
    basis=_basis(tuple(tuple(r) for r in code['checks']))
    checks=[]
    for pivot,mask in basis:
        indices=[]
        mask&=~(1<<pivot)
        while mask:
            bit=mask&-mask
            indices.append(bit.bit_length()-1)
            mask-=bit
        checks.append((pivot,indices))
    def encode(bits):
        out=np.zeros((len(bits),code['N']),dtype=np.uint8)
        out[:,code['systematic_positions']]=bits
        for pivot,indices in checks:
            if indices:
                out[:,pivot]=np.bitwise_xor.reduce(out[:,indices],axis=1)
        return out
    return encode


def _polar(code):
    from .matrix_code import inverse_gf2,message_map,reverse_indices
    systematic=inverse_gf2(message_map(dict(code))).T if code.get('systematic') else None
    permutation=reverse_indices(code['N']) if code.get('bit_reversal') else None
    support=sorted((int(index),row) for index,row in code.get('support',{}).items())
    def encode(bits):
        free=bits if systematic is None else (bits@systematic)&1
        u=np.zeros((len(bits),code['N']),dtype=np.uint8)
        u[:,code['profile']]=free
        for j,indices in support:
            u[:,j]=np.bitwise_xor.reduce(u[:,indices],axis=1)
        x=u
        step=1
        while step<code['N']:
            pairs=x.reshape(len(x),-1,2*step)
            pairs[:,:,:step]^=pairs[:,:,step:]
            step*=2
        return x if permutation is None else x[:,permutation]
    return encode


def build(code):
    family=code['family']
    if family=='x_uncoded':
        return lambda bits:bits
    if family in ('ldpc','binary_linear'):
        return _ldpc(code)
    if family.startswith('x_'):
        from .programs import custom_encode
        return lambda bits:custom_encode(code,bits)
    convert=_polar(code)
    return lambda bits:convert(append_crc(bits,code.get('crc')))


def random_bits(rng,frames,n):
    # Independent of the size of an uncommitted suffix.
    return rng.integers(0,2,size=(frames,n),dtype=np.uint8)


class BitComparison:
    """Bypass FEC and compare sign decisions against the transmitted bits."""
    def statistics(self,llr):
        errors=np.count_nonzero(llr<0,axis=1).astype(np.uint32)
        return errors>0,errors
