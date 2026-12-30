"""Paper examples, independent GF moments, enumeration and existing SCL API."""
import itertools,json
import numpy as np
import pytest
from fastapi.testclient import TestClient
from polar_sim.generator import generate
from polar_sim.ebch import PRIMITIVE,field,parent,parameters
from polar_sim.matrix_code import generator_matrix,encode_message
from polar_sim.model import normalize_code,normalize_config
from polar_sim.decoder import SclFast,run_chunk
from polar_sim.store import Store
from polar_sim.web import create_app
from test_dev_core import auth

def gf_mul(a,b,n,polynomial):
    value=0
    while b:
        if b&1:value^=a
        b>>=1;a<<=1
        if a&n:a^=polynomial
    return value

def check_moments(words,poly,d):
    # Independent scalar polynomial multiplication, all exponents, all output positions.
    n=words.shape[1]
    for row in words:
        for e in range(d-1):
            syndrome=0
            for x in np.flatnonzero(row):
                power=1
                for _ in range(e):power=gf_mul(power,int(x),n,poly)
                syndrome^=power
            assert syndrome==0,(e,syndrome)

def test_paper_examples_2_3_and_exact_small_weight_spectrum():
    mother=generate(dict(family='ebch',N=16,payload=7,ebch_distance=6,method='bec',bit_reversal=True))
    assert mother['profile']==[3,5,7,11,13,14,15]
    assert mother['support']=={'6':[3],'9':[5],'10':[3,5],'12':[3,5]}
    sub=generate(dict(family='ebch',N=16,payload=6,ebch_distance=6,method='bec',erasure_probability=.5,bit_reversal=True))
    assert sub['profile']==[5,7,11,13,14,15] and sub['support']=={'9':[5],'10':[5],'12':[5]}
    for c in [mother,sub]:
        messages=np.asarray(list(itertools.product([0,1],repeat=c['K'])),dtype=np.uint8)
        words=encode_message(c,messages);weights=words.sum(axis=1)
        assert weights[weights>0].min()==6 and np.all(weights%2==0)
        check_moments(words,0x19,6)
    assert sub['metadata']['construction']['additional_zero_frozen_positions']==[3]

@pytest.mark.parametrize('bit_reversal',[False,True])
@pytest.mark.parametrize('systematic',[False,True])
def test_actual_output_membership_systematic_and_crc(bit_reversal,systematic):
    c=generate(dict(family='ebch',N=16,payload=4,crc=dict(width=3,polynomial='0xb'),ebch_distance=6,
        method='ga',bit_reversal=bit_reversal,systematic=systematic))
    assert c['K']==7 and c['family'] in ('polar_subcode','pac')
    words=generator_matrix(c);check_moments(words,0x19,6)
    messages=np.random.default_rng(52).integers(0,2,(20,c['K']),dtype=np.uint8)
    encoded=encode_message(c,messages);check_moments(encoded,0x19,6)
    if systematic:np.testing.assert_array_equal(encoded[:,c['systematic_positions']],messages)
    assert 'CRC3' in c['name'] and normalize_code(c)['code_hash']==c['code_hash']
    cfg=normalize_config(dict(snrs=[-2],seed='124',list_size=8,chunk_size=20,batch_size=7),[c])
    r=run_chunk('test',c,cfg,0,0,20)
    assert r['frames']==r['ber_frames']==r['scl_frames']==20 and r['scl_errors']==r['errors']

@pytest.mark.parametrize('method',['pw','rm_pw','bec','ga','rm_ga','5g'])
def test_profile_selected_from_mother_free_positions_only(method):
    c=generate(dict(family='ebch',N=64,payload=24,ebch_distance=8,method=method,bit_reversal=True))
    info=c['metadata']['construction'];assert set(c['profile'])<=set(info['mother_free_positions'])
    full_ranking=[]
    # Derive the full ordering by growing the prefix; independent of eBCH selection.
    for k in (range(1,65) if method not in ('ga','rm_ga') else []):
        next_code=generate(dict(N=64,payload=k,method=method))
        # GA depends on payload/N; fix it by testing other methods against full order.
        if method not in ('ga','rm_ga'):full_ranking.append(next(iter(set(next_code['profile'])-set(full_ranking))))
    if full_ranking:assert c['profile']==sorted([j for j in full_ranking if j in info['mother_free_positions']][:24])
    assert all(set(s)<=set(c['profile']) and max(s)<int(j) for j,s in c['support'].items())
    check_moments(generator_matrix(c),int(info['primitive_polynomial'],0),8)

def test_large_paper_dimensions_and_distance_tradeoff():
    c=generate(dict(family='ebch',N=1024,payload=512,ebch_distance=28,method='ga',design_snr_db=2,bit_reversal=True))
    info=c['metadata']['construction'];assert info['parent_dimension']==893 and info['parent_check_rank']==131
    assert len(info['additional_zero_frozen_positions'])==381 and info['distance_lower_bound']==28
    assert info['exact_minimum_distance'] is None and info['basis_optimized'] is False
    assert info['distance_certificate']['valid_for_code_hash']==c['code_hash']
    # The paper's very high-distance parent is valid but not a promise of efficient list decoding.
    p=parameters(1024,116);assert p[-1]==513

@pytest.mark.parametrize('m',range(1,15))
def test_default_field_is_primitive_and_small_repetition(m):
    n=2**m;exp,log=field(n,PRIMITIVE[m]);assert len(set(exp))==n-1
    if n<=64:
        c=generate(dict(family='ebch',N=n,payload=1,ebch_distance=n,method='pw'))
        assert c['profile']==[n-1] and c['support']=={} and generator_matrix(c).sum()==n

@pytest.mark.parametrize('updates',[
    dict(ebch_distance=7),dict(ebch_distance=34),dict(ebch_distance=0),
    dict(payload=24,ebch_distance=8),dict(payload=12,crc=dict(width=8,polynomial='0x107'),ebch_distance=8),
    dict(ebch_polynomial='0x21'),dict(ebch_polynomial='0x20'),dict(ebch_polynomial='junk'),
    dict(expressions='u[6] = u[3]'),dict(pac_generator=[1,1])])
def test_invalid_requests_rejected(updates):
    with pytest.raises(ValueError):generate(dict(dict(family='ebch',N=32,payload=10,ebch_distance=8),**updates))

def test_default_bit_reversal_false_and_legacy_hash_unchanged(tmp_path):
    c=generate(dict(family='ebch',N=16,payload=7,ebch_distance=6,method='bec'))
    assert c['bit_reversal'] is False and c['profile']==[3,6,7,11,13,14,15]
    store=Store(tmp_path);store.import_codes(c)
    with pytest.raises(ValueError,match='重复|相同|已存在'):store.import_codes(dict(c,name='rename'))
    old=generate(dict(N=16,payload=8));assert normalize_code(old)['code_hash']==old['code_hash']
    altered=dict(c,profile=c['profile'][1:],K=6,payload=6,support={j:[i for i in s if i!=3] for j,s in c['support'].items() if any(i!=3 for i in s)})
    new=normalize_code(altered);assert new['code_hash']!=c['metadata']['construction']['distance_certificate']['valid_for_code_hash']

def test_api_schema_ui_and_duplicate_without_data_changes(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        auth(client,app)
        r=client.post('/api/codes/generate',json=dict(family='ebch',N=16,payload=6,ebch_distance=6,method='bec',bit_reversal=True,save=True))
        assert r.is_success,r.text;c=r.json();assert c['family']=='polar_subcode' and c['schema_version']==1
        assert c['profile']==[5,7,11,13,14,15]
        assert 'ebch-example-large' in client.get('/').text
        assert 'ebch_distance' in json.dumps(app.openapi())
        assert client.post('/api/codes/generate',json=dict(family='ebch',N=16,payload=10,ebch_distance=6)).status_code==400
