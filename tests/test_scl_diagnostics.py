"""Independent list search, AWGN likelihoods, sparse records and old data."""
from copy import deepcopy
import csv,hashlib,io,json
import numpy as np
import pytest
from fastapi.testclient import TestClient
from polar_sim.decoder import SclFast,run_chunk,kernel_sha256
from polar_sim.generator import generate
from polar_sim.matrix_code import reverse_indices
from polar_sim.store import Store
from polar_sim.scl_diagnostics import COUNTERS,validate
from polar_sim.engine import Sequence
from polar_sim.web import create_app

def generator(n):
    matrix=np.array([[1]],dtype=np.uint8)
    while len(matrix)<n:matrix=np.kron(matrix,np.array([[1,0],[1,1]],dtype=np.uint8))
    return matrix

def reference_llr(observation,prefix,phi):
    n=len(observation)
    if n==1:return observation[0]
    h=n//2;a,b=observation[:h],observation[h:]
    if phi<h:
        return reference_llr(np.sign(a)*np.sign(b)*np.minimum(abs(a),abs(b)),prefix,phi)
    partial=np.asarray(prefix[:h],dtype=np.uint8)@generator(h)%2
    return reference_llr(b+(1-2*partial.astype(float))*a,prefix[h:],phi-h)

def reference_list(observation,code,L):
    paths=[((),0.)];first=-1
    for phi in range(code['N']):
        candidates=[]
        for prefix,pm in paths:
            llr=reference_llr(observation,prefix,phi)
            decisions=(0,1) if phi in code['profile'] else (sum(prefix[i] for i in code['support'].get(str(phi),[]))%2,)
            for bit in decisions:candidates.append((prefix+(bit,),pm+abs(llr)*((llr<0)!=bool(bit))))
        paths=sorted(candidates,key=lambda t:t[1])[:L]
        if first<0 and not any(not any(p) for p,_ in paths):first=phi
    return paths,first

def crc_legal(message,code):
    if not code.get('crc'):return True
    value=0;width=code['crc']['width'];poly=int(code['crc']['polynomial'],0)
    for bit in message:
        value=(value<<1)|int(bit)
        if value>>width:value^=poly
    return value==0

@pytest.mark.parametrize('family',['polar','pac'])
@pytest.mark.parametrize('systematic,bit_reversal,crc',[(False,False,None),(True,True,None),(False,True,dict(width=3,polynomial='0xb')),(True,False,dict(width=3,polynomial='0xb'))])
def test_independent_pruning_terminal_and_exact_likelihood(family,systematic,bit_reversal,crc):
    code=generate(dict(N=16,payload=5 if crc else 8,family=family,systematic=systematic,bit_reversal=bit_reversal,crc=crc))
    d=SclFast(code,8);llr=np.random.default_rng(870).normal(.1,2,(65,16))
    fer,bits,diag,scores=d.diagnostics(llr)
    old,old_bits=d.statistics(llr)
    np.testing.assert_array_equal(fer,old);np.testing.assert_array_equal(bits,old_bits)
    checked=0
    for row in np.flatnonzero(fer):
        natural=llr[row,reverse_indices(16)] if bit_reversal else llr[row]
        paths,first=reference_list(natural,code,8)
        words=[np.asarray(prefix,dtype=np.uint8)@generator(16)%2 for prefix,_ in paths]
        words=[w[reverse_indices(16)] if bit_reversal else w for w in words]
        messages=[word[code['systematic_positions']] if systematic else np.asarray(prefix)[code['profile']] for (prefix,_),word in zip(paths,words)]
        legal=[j for j,m in enumerate(messages) if crc_legal(m,code)]
        selected=min(legal or range(len(paths)),key=lambda j:paths[j][1])
        ratios=[-float(word@llr[row]) for word in words]
        assert diag[row,0]==(1 if first>=0 else 2)
        assert diag[row,1]==first and diag[row,3]==len(legal)
        assert scores[row,0]==pytest.approx(paths[selected][1])
        assert scores[row,2]==pytest.approx(ratios[selected])
        if first<0:assert scores[row,1]==pytest.approx(next(pm for p,pm in paths if not any(p)))
        else:assert np.isnan(scores[row,1])
        if legal:
            best=max(ratios[j] for j in legal)
            assert scores[row,3]==pytest.approx(best)
            assert bool(diag[row,2]&1)==(best>1e-10)
            assert bool(diag[row,2]&2)==(best>ratios[selected]+1e-10)
            assert bool(diag[row,2]&4)==(ratios[selected]>1e-10)
        else:assert np.isnan(scores[row,3]) and diag[row,2]&16
        checked+=1
    assert checked>=10

def task_fixture(store):
    code=store.import_codes(generate(dict(N=16,payload=8)))[0];seq=store.create_sequence('SCL diagnosis')
    task=store.create_batch(seq['id'],[code['code_hash']],[4],dict(snrs=[-3],seed='87565',adaptive=False,
        min_frames=8,max_frames=64,extended_max_frames=64,auto_extend=False,chunk_size=8,batch_size=3),start=False)[0]
    return code,seq,task

def test_mixed_old_chunks_audit_and_streaming_csv(tmp_path):
    store=Store(tmp_path);code,seq,task=task_fixture(store)
    old=run_chunk(task['id'],code,task['config'],0,0,8)
    for field in [*COUNTERS,'scl_records','scl_diagnostics_version','scl_kernel_sha256']:old.pop(field)
    store.commit(task,old)
    from legacy_chunks import legacy_files
    legacy_files(store,task['id'])
    preserved={p:p.read_bytes() for p in store.task_dir(task['id']).joinpath('chunks').iterdir()}
    historical=store.task_dir(task['id'])/'fer-v1.1.0.csv';historical.write_bytes(b'old real results\n');preserved[historical]=historical.read_bytes()
    before=store.get_task(task['id']);csv_old=list(csv.DictReader(io.StringIO(store.csv_bytes([before]).decode('utf-8-sig'))))[0]
    assert csv_old['scl_pruned']=='' and csv_old['scl_frames']==''
    result=run_chunk(task['id'],code,task['config'],0,1,8);store.commit(task,result)
    point=store.get_task(task['id'])['points'][0]
    assert point['scl_frames']==8 and not point['scl_complete']
    store.audit_task(task['id']);point2=store.get_task(task['id'])['points'][0]
    assert all(point2[k]==point[k] for k in COUNTERS)
    assert point2['scl_pruned']+point2['scl_competition']==point2['scl_errors']
    markers=store.chunk_markers(task['id'],code['code_hash'],0)
    content=b''.join(store.scl_error_csv(store.get_task(task['id']),markers))
    rows=list(csv.DictReader(io.StringIO(content.decode('utf-8-sig'))))
    assert len(rows)==result['errors'] and all(int(r['frame_in_point'])>=8 for r in rows)
    for record,row in zip(result['scl_records'],rows):assert float(row['selected_log_likelihood_ratio'])==record['selected_log_likelihood_ratio']
    store.publish(task['id']);assert all(p.read_bytes()==v for p,v in preserved.items())

def test_budget_cut_truncates_diagnostics_and_rejects_corrupt_records(tmp_path):
    store=Store(tmp_path);code,_,task=task_fixture(store)
    store.status(task['id'],'queued');task=store.get_task(task['id']);context=Sequence(task,2)
    key,chunk,n=context.reserve();result=run_chunk(task['id'],code,task['config'],0,chunk,n)
    corrupt=deepcopy(result);corrupt['scl_pruned']+=1
    with pytest.raises(ValueError,match='累计计数'):store.commit(task,corrupt)
    assert not store.chunk_marker(task['id'],code['code_hash'],0,0).exists()
    task['cap']=5;task['config']['max_frames']=5;context.task=task
    assert context.receive(result,store)==1
    point=store.get_task(task['id'])['points'][0]
    assert point['frames']==point['ber_frames']==point['scl_frames']==5
    record=store.chunk_record(task['id'],0)
    with np.load(io.BytesIO(record.archive_bytes())) as archive:assert np.all(archive['scl_errors']['frame']<5)
    store.audit_task(task['id']);assert store.get_task(task['id'])['points'][0]['scl_frames']==5

def test_batch_seed_and_likelihood_normalization_unchanged(tmp_path):
    store=Store(tmp_path);code,_,task=task_fixture(store);cfg=task['config']
    a=run_chunk(task['id'],code,cfg,0,5,67);b=run_chunk(task['id'],code,dict(cfg,batch_size=67),0,5,67)
    np.testing.assert_array_equal(a['packed'],b['packed']);np.testing.assert_array_equal(a['packed_bit_errors'],b['packed_bit_errors'])
    for field in a['scl_records'].dtype.names:
        np.testing.assert_array_equal(a['scl_records'][field],b['scl_records'][field])
    validate(a['scl_records'],a,np.unpackbits(a['packed'],bitorder='little')[:67],16,4)
    rho=10**(cfg['snrs'][0]/10);z=np.random.default_rng(int(cfg['seed'])+5).normal(size=(67,16))
    llr=2*rho*(1+z/np.sqrt(2*(8/16)*rho));_,_,_,scores=SclFast(code,4).diagnostics(llr)
    np.testing.assert_allclose(a['scl_records']['selected_log_likelihood_ratio'],scores[a['scl_records']['frame'],2])
    # For R != .5 the persisted score must use the true channel LLR, 4R*rho*y.
    other=generate(dict(N=16,payload=4));r=run_chunk('x',other,cfg,0,5,67)
    llr=2*rho*(1+z/np.sqrt(2*(4/16)*rho));_,_,_,scores=SclFast(other,4).diagnostics(llr)
    np.testing.assert_allclose(r['scl_records']['selected_log_likelihood_ratio'],scores[r['scl_records']['frame'],2]*.5)

def test_web_error_export_auth_and_chunks(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        script=client.get('/diagnostics-v120.js')
        assert script.is_success and 'application/javascript' in script.headers['content-type']
        assert 'data-scl-diagnostics' in script.text and '/diagnostics-v120.js' in client.get('/').text
        assert client.get('/api/tasks/unknown/scl-errors.csv').status_code==401
        token=json.loads((tmp_path/'first_login.json').read_text(encoding='utf-8'))['setup_token']
        client.post('/api/auth/setup',json=dict(token=token,password='SclTest!2026'))
        login=client.post('/api/auth/login',json=dict(password='SclTest!2026')).json();client.headers['X-CSRF-Token']=login['csrf']
        store=app.state.store;code,_,task=task_fixture(store)
        result=run_chunk(task['id'],code,task['config'],0,0,8);store.commit(task,result)
        response=client.get('/api/tasks/'+task['id']+'/scl-errors.csv')
        assert response.is_success and 'scl_errors.csv' in response.headers['content-disposition']
        rows=list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))));assert len(rows)==result['errors']
        assert not list((tmp_path/'exports').glob('scl_errors_*.csv'))

