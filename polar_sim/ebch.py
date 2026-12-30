"""Binary eBCH parents in standard digit order; Trifonov/Miloslavskaya (2016).

Moment checks sum(c_i*x_i**j)=0, 0<=j<d-1, are expanded in GF(2),
mapped through the actual Polar output permutation, and reduced at RIGHTMOST
pivots. This produces causal freezing constraints, not a cyclic-coordinate BCH
generator attached to an arbitrary Polar profile. No additional runtime dependency.
"""
from dataclasses import dataclass
from functools import lru_cache
from copy import deepcopy
import numpy as np
from .model import integer
from .matrix_code import reverse_indices

PRIMITIVE={1:0x3,2:0x7,3:0xb,4:0x19,5:0x25,6:0x43,7:0x89,
           8:0x11d,9:0x211,10:0x409,11:0x805,12:0x1053,13:0x201b,14:0x4443}
REFERENCE=dict(title='Polar Subcodes',authors=['Peter Trifonov','Vera Miloslavskaya'],year=2016,
    doi='10.1109/JSAC.2015.2504269',url='https://arxiv.org/abs/1511.01646',sections=['2.3','4.1','5.1.1'])

def cosets(n,d):
    covered=set();groups=[]
    for e in range(1,d-1):
        if e in covered:continue
        values=[];x=e
        while x not in values:values.append(x);x=(2*x)%(n-1)
        covered.update(values);groups.append(tuple(values))
    return tuple(groups)

def parameters(n,d,polynomial=None):
    n=integer(n,'eBCH N',2,16384)
    if n&(n-1):raise ValueError('eBCH N 必须是 2 的幂')
    d=integer(d,'eBCH 设计距离',2,n)
    if d%2:raise ValueError('二元 eBCH 设计距离应为偶数（2～N）')
    m=n.bit_length()-1
    poly=PRIMITIVE[m] if polynomial in (None,'') else integer(polynomial,'GF 本原多项式',n,2*n-1)
    if not poly&1:raise ValueError('GF 本原多项式常数项必须为 1')
    groups=cosets(n,d)
    return n,d,poly,groups,n-1-sum(len(c) for c in groups)

@lru_cache(maxsize=16)
def field(n,poly):
    """Validate x is primitive, then make exponent/log tables, incl. alpha^0=1."""
    log=[-1]*n;exp=[];value=1
    for i in range(n-1):
        if not 0<value<n or log[value]!=-1:raise ValueError('所填多项式不是以 x 为本原元的 GF(2^m) 本原多项式')
        log[value]=i;exp.append(value);value<<=1
        if value&n:value^=poly
    if value!=1:raise ValueError('GF 本原元循环验证失败')
    return tuple(exp),tuple(log)

def causal_reduce(rows):
    pivots={}
    for row in rows:
        for p in sorted(pivots,reverse=True):
            if row>>p&1:row^=pivots[p]
        if not row:continue
        p=row.bit_length()-1
        for q in pivots:
            if pivots[q]>>p&1:pivots[q]^=row
        pivots[p]=row
    return tuple((p,row^(1<<p)) for p,row in sorted(pivots.items()))

@dataclass(frozen=True)
class Parent:
    n:int
    d:int
    polynomial:int
    free:tuple
    constraints:tuple
    coset_sizes:tuple

@lru_cache(maxsize=8)
def parent(n,d,poly,bit_reversal=False):
    n,d,poly,groups,dimension=parameters(n,d,poly);exp,log=field(n,poly)
    if dimension==1:
        # The only full-rank one-dimensional even eBCH parent is repetition.
        constraints=tuple((j,0) for j in range(n-1))
    else:
        permutation=reverse_indices(n) if bit_reversal else None
        def rows():
            yield 1 # Even parity of x equals u[0] for either output permutation.
            for group in groups:
                e=min(group);values=np.asarray([0 if x==0 else exp[e*log[x]%(n-1)] for x in range(n)],dtype=np.uint16)
                if permutation is not None:values=values[permutation]
                # H*F.T: transpose butterfly, unlike the encoder's u*F.
                step=1
                while step<n:
                    blocks=values.reshape(-1,2*step);blocks[:,step:]^=blocks[:,:step];step*=2
                for b in range(n.bit_length()-1):
                    yield int.from_bytes(np.packbits(((values>>b)&1).astype(np.uint8),bitorder='little').tobytes(),'little')
        constraints=causal_reduce(rows())
    pivots={p for p,_ in constraints};free=tuple(j for j in range(n) if j not in pivots)
    if len(free)!=dimension:raise ValueError('eBCH 校验矩阵秩与循环陪集维数不符')
    forced=sum(1<<p for p,_ in constraints)
    if any(mask>>p or mask&forced for p,mask in constraints):raise ValueError('eBCH 校验矩阵没有归约为因果自由位表达式')
    return Parent(n,d,poly,free,constraints,tuple((min(c),len(c)) for c in groups))

def compile_parent(raw,n,k,ranking,bit_reversal):
    n,d,poly,groups,dimension=parameters(n,raw.get('ebch_distance',28),raw.get('ebch_polynomial'))
    if k>dimension:raise ValueError(f'eBCH 母码维数仅为 {dimension}，目标 K={k}（含 CRC）超出；请降低设计距离或信息位数')
    mother=parent(n,d,poly,bit_reversal);allowed=set(mother.free)
    profile=sorted([i for i in ranking if i in allowed][:k]);mask=sum(1<<i for i in profile)
    support={str(p):[i for i in profile if row>>i&1] for p,row in mother.constraints if row&mask}
    details=dict(template='ebch_polar_subcode',reference=deepcopy(REFERENCE),design_distance=d,
        parent_dimension=dimension,parent_check_rank=n-dimension,primitive_polynomial=hex(poly),
        field_basis='1,x,...,x^(m-1)',code_locators='integer output position in polynomial basis (standard digit order)',
        polar_transform='F^tensor_m with optional output bit-reversal',
        moment_exponent_range=[0,d-2],mother_free_positions=list(mother.free),
        additional_zero_frozen_positions=sorted(allowed-set(profile)),dynamic_frozen_count=len(support),
        dynamic_terms=sum(len(s) for s in support.values()),basis_optimized=False,
        distance_lower_bound=d,exact_minimum_distance=None)
    return profile,support,details
