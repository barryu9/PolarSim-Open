import itertools, json, math
from pathlib import Path
import numpy as np
import pytest
from scipy.integrate import quad
from polar_sim.decoder import SclFast, run_chunk, kernel_sha256
from polar_sim.ga import log_phi, minus_mean
from polar_sim.generator import generate
from polar_sim.model import normalize_code, normalize_config, native_design


@pytest.mark.parametrize('width,poly',[(17,'0x20009'),(24,'0x1864cfb'),(32,'0x104c11db7')])
def test_crc_wide_native_matches_independent_polynomial_terminal_selection(width,poly):
    c=generate(dict(N=64,payload=8,crc=dict(width=width,polynomial=poly),method='pw'))
    decoder=SclFast(c,16);llr=np.random.default_rng(9374).normal(loc=.7,scale=3,size=(12,64))
    flags,paths,metrics,active=decoder.evaluate(llr,True)
    polynomial=int(poly,0)
    def remainder(bits):
        value=0
        for b in bits:
            value=(value<<1)|int(b)
            if value>>width:value^=polynomial
        return value
    expected=[]
    for row in range(len(llr)):
        candidates=[i for i in range(16) if active[row,i]]
        valid=[i for i in candidates if remainder(paths[row,i,c['profile']])==0]
        best=min(valid or candidates,key=lambda i:(metrics[row,i],i))
        expected.append(bool(paths[row,best,c['profile'][:c['payload']]].any()))
    np.testing.assert_array_equal(flags,expected)
    assert kernel_sha256([c])!=kernel_sha256()

def test_crc_polynomial_expression_and_production_kernel():
    c=generate(dict(N=16,payload=4,crc=dict(width=8,polynomial='x^8+x^2+x+1')))
    assert c['crc']['polynomial']=='0x107'
    assert kernel_sha256([c])=='0395e9a6af284ab201e6489afd529e5084d20e69a77ee5f94b77521b7ba62e50'
    with pytest.raises(ValueError):generate(dict(N=64,payload=8,crc=dict(width=33,polynomial='0x200000001')))

def test_ga_integral_independent_recursion_and_rm_priority():
    # Direct N(m,2m) expectation, distinct from the implementation's stable sech integral.
    for m in (.01,.1,1.,4.,12.):
        integrand=lambda z: math.exp(-z*z/2)/math.sqrt(2*math.pi)*(1-math.tanh((m+math.sqrt(2*m)*z)/2))
        reference=quad(integrand,-12,12,epsabs=1e-12)[0]
        assert math.exp(log_phi(m))==pytest.approx(reference,rel=1e-9,abs=1e-12)
        minus=minus_mean(m)
        assert math.exp(log_phi(minus))==pytest.approx(1-(1-reference)**2,rel=1e-9,abs=1e-12)
    assert generate(dict(N=8,payload=4,method='ga',design_snr_db=2))['profile']==[3,5,6,7]
    rm=generate(dict(N=32,payload=8,method='rm_ga',design_snr_db=1.5))
    omitted=[i for i in range(32) if i not in rm['profile']]
    assert min(i.bit_count() for i in rm['profile'])>=max(i.bit_count() for i in omitted)

def test_nr_all_mother_lengths_dimension_and_reliability():
    table=json.loads((Path(__file__).parents[1]/'polar_sim/nr_reliability.json').read_text())
    assert table['official_table_checked'] and table['matched_entries']==1024
    order=table['least_to_most_reliable'];assert sorted(order)==list(range(1024))
    assert order[:16]==[0,1,2,4,8,16,32,3,5,64,9,6,17,10,18,128]
    for n in (32,64,128,256,512,1024):
        allowed=[i for i in order if i<n]
        for k in (1,n//2,n):
            c=generate(dict(N=n,payload=k,method='5g'))
            assert c['profile']==sorted(allowed[-k:])
            assert c['metadata']['construction']['full_nr_chain'] is False
    for raw in (dict(N=16,payload=8,method='5g'),dict(N=2048,payload=1024,method='5g')):
        with pytest.raises(ValueError):generate(raw)

def test_pac_generator_exhaustive_causal_equivalence():
    # Independent convolution recurrence, not pac_columns(), for every message.
    c=generate(dict(family='pac',N=8,payload=4,method='rm_pw',pac_generator=[1,1,1]))
    design=native_design(c)
    assert c['profile']==[3,5,6,7]
    for message in itertools.product((0,1),repeat=4):
        v=[0]*8
        for p,b in zip(c['profile'],message):v[p]=b
        u=[sum(g*v[j-d] for d,g in enumerate(c['pac_generator']) if j>=d)%2 for j in range(8)]
        reconstructed=[0]*8
        for j in range(8):
            reconstructed[j]=u[j] if j in c['profile'] else sum(reconstructed[i] for i in c['support'].get(str(j),[]))%2
        assert reconstructed==u
        assert all(design['columns'][j]==sum(1<<i for i in c['support'].get(str(j),[])) for j in range(8))

def code(name='test', dynamic=False):
    return normalize_code(dict(N=8, K=4, profile=[1,3,5,7], name=name,
        family='polar_subcode' if dynamic else 'polar', support={'6':[1,3]} if dynamic else {}))

def config(**updates):
    return dict(snrs=[-.5,1.25],seed='93847498237',list_size=4,chunk_size=2,batch_size=1,
        min_frames=4,max_frames=4,extended_max_frames=8,relative_halfwidth=.00001,auto_extend=True,**updates)

def test_batch_rng_preserves_full_chunk_flags():
    c=code(dynamic=True)
    cfg=normalize_config(dict(config(),chunk_size=257,batch_size=257),[c])
    a=run_chunk('t',c,cfg,0,7,257)
    cfg['batch_size']=13
    b=run_chunk('t',c,cfg,0,7,257)
    np.testing.assert_array_equal(a['packed'],b['packed'])
    assert a['errors']==b['errors']
