"""Statistics, code-space identity, old chunks, systematic CRC, and interruption recovery."""
from copy import deepcopy
import csv,hashlib,io,json
from pathlib import Path
import numpy as np
import pytest
from polar_sim.decoder import SclFast,run_chunk
from polar_sim.engine import Sequence
from polar_sim.generator import generate
from polar_sim.model import normalize_code,digest
from polar_sim.matrix_code import parse_matrix,causal_from_matrix,encode_message,message_map,polar_transform
from polar_sim.store import Store
from polar_sim.update_service import inspect_archive
from polar_sim.plot_export import snapshot,export_code
import zipfile

@pytest.mark.parametrize('crc',[None,{'width':3,'polynomial':'0xb'}])
def test_fer_bit_exact_and_ber_matches_selected_path(crc):
    code=generate(dict(N=16,payload=5 if crc else 8,crc=crc,method='pw'))
    decoder=SclFast(code,8);llr=np.random.default_rng(7).normal(size=(100,16))*3
    old,paths,metrics,active=decoder.evaluate(llr,True)
    flags,counts=decoder.statistics(llr)
    assert np.array_equal(old,flags)
    for index in range(len(llr)):
        valid=[]
        for j in np.flatnonzero(active[index]):
            syndrome=0
            if decoder.weights is not None:
                for pos,w in zip(code['profile'],decoder.weights):
                    if paths[index,j,pos]:syndrome^=int(w)
            if not syndrome:valid.append(j)
        eligible=valid or list(np.flatnonzero(active[index]));best=min(eligible,key=lambda j:metrics[index,j])
        assert counts[index]==int(paths[index,best,code['profile'][:code['payload']]].sum())

def test_old_hash_and_reference_matrix_rowspace():
    code=generate(dict(N=16,payload=8))
    expected=digest(dict(N=16,profile=code['profile'],columns_hex=['0x0']*16,payload=8,crc=None))
    assert code['code_hash']==expected
    fixture=Path(__file__).resolve().parent/'fixtures/Spec_n256_k128_d24_f32_a16_A10161_s0_i4_Z_2G.txt'
    matrix=parse_matrix(fixture.read_text(encoding='ascii'))
    result=normalize_code(dict(precoding_matrix=matrix.tolist(),name='reference'))
    assert result['N']==256 and result['K']==128
    u=(np.random.default_rng(3).integers(0,2,size=(12,128),dtype=np.uint8)@matrix)%2
    for j in range(256):
        if j not in result['profile']:
            expected=np.bitwise_xor.reduce(u[:,result['support'].get(str(j),[])],axis=1,initial=np.uint8(0))
            assert np.array_equal(u[:,j],expected)

@pytest.mark.parametrize('bit_reversal',[False,True])
@pytest.mark.parametrize('family',['polar','pac'])
def test_systematic_encoder_and_zero_noise_statistics(bit_reversal,family):
    code=generate(dict(N=16,payload=8,systematic=True,bit_reversal=bit_reversal,family=family))
    rng=np.random.default_rng(3);message=rng.integers(0,2,(20,8),dtype=np.uint8)
    word=encode_message(code,message)
    assert np.array_equal(word[:,code['systematic_positions']],message)
    decoder=SclFast(code,4)
    flags,counts=decoder.statistics(np.ones((4,16))*80)
    assert not flags.any() and not counts.any()
    # Arbitrary valid codewords are recovered, then projected onto systematic positions.
    # Distinct positive magnitudes model a continuous AWGN observation while
    # retaining every transmitted sign and the legacy decoder's tie convention.
    natural_llr=(1-word.astype(float)*2)*(80+rng.random(word.shape))
    if bit_reversal:natural_llr=natural_llr[:,decoder.permutation]
    _,paths,pm,active=decoder.evaluate(natural_llr,True)
    selected=np.array([paths[i,np.argmin(np.where(active[i],pm[i],np.inf)),code['profile']] for i in range(len(message))])
    assert np.array_equal(selected@message_map(dict(code)).T%2,message)

def test_legacy_chunks_preserved_mixed_ber_and_audit(tmp_path):
    store=Store(tmp_path);code=store.import_codes(dict(N=16,payload=8,profile=list(range(8,16)),name='legacy'))[0]
    seq=store.create_sequence('legacy')
    task=store.create_batch(seq['id'],[code['code_hash']],[4],dict(snrs=[0],min_frames=8,max_frames=32,extended_max_frames=32,auto_extend=False,chunk_size=8))[0]
    result=run_chunk(task['id'],code,task['config'],0,0,8)
    for field in ['bit_errors','packed_bit_errors','ber_frames','bit_total']:result.pop(field)
    store.commit(task,result)
    from legacy_chunks import legacy_files
    legacy_files(store,task['id'])
    old={p:p.read_bytes() for p in store.task_dir(task['id']).joinpath('chunks').iterdir()}
    row=store.get_task(task['id']);assert row['points'][0]['BER'] is None
    exported=list(csv.DictReader(io.StringIO(store.csv_bytes([row]).decode('utf-8-sig'))))
    assert exported[0]['BER']==''
    store.commit(row,run_chunk(task['id'],code,row['config'],0,1,8))
    before=store.get_task(task['id'])['points'][0]
    store.audit_task(task['id']);after=store.get_task(task['id'])['points'][0]
    assert before['bit_errors']==after['bit_errors'] and after['ber_frames']==8 and after['frames']==16 and not after['ber_complete']
    assert all(p.read_bytes()==value for p,value in old.items())
    historical=store.task_dir(task['id'])/'fer.csv';historical.write_bytes(b'old FER result\n')
    store.publish(task['id']);assert historical.read_bytes()==b'old FER result\n'
    # Simulate interruption after immutable marker publication but before the counters.
    raw=deepcopy(store._rows[task['id']]);raw['points'][0].update(frames=8,errors=result['errors'],next_chunk=1)
    store.update_task(task['id'],points=raw['points']);Store(tmp_path).audit_task(task['id'])
    assert Store(tmp_path).get_task(task['id'])['points'][0]['frames']==16

def test_systematic_crc_terminal_uses_message_mapping():
    code=generate(dict(N=16,payload=5,crc=dict(width=3,polynomial='0xb'),systematic=True))
    decoder=SclFast(code,8);rng=np.random.default_rng(33);llr=rng.normal(size=(30,16))*3
    flags,counts=decoder.statistics(llr)
    _,paths,metrics,active=decoder.evaluate(llr,True)
    mapping=message_map(dict(code));crc_weights=decoder.weights
    for index in range(len(llr)):
        candidates=[];messages={}
        for j in np.flatnonzero(active[index]):
            message=paths[index,j,code['profile']]@mapping.T%2;messages[j]=message
            syndrome=0
            for bit,w in zip(message,crc_weights):
                if bit:syndrome^=int(w)
            if not syndrome:candidates.append(j)
        failed=not candidates
        best=min(candidates or list(messages),key=lambda j:metrics[index,j])
        count=int(messages[best][:5].sum())
        assert counts[index]==count and bool(flags[index])==(failed or count>0)

@pytest.mark.parametrize('family',['polar','pac'])
@pytest.mark.parametrize('crc',[None,{'width':24,'polynomial':'0x1864cfb'},{'width':32,'polynomial':'0x104c11db7'}])
def test_metrics_kernel_fer_matches_legacy_wide_crc(family,crc):
    code=generate(dict(N=64,payload=8,crc=crc,family=family,method='5g'))
    d=SclFast(code,8);llr=np.random.default_rng(31).normal(size=(80,64))*2
    assert np.array_equal(d.errors(llr),d.statistics(llr)[0])

def test_update_versions_integrity_and_user_data_protection(tmp_path):
    def package(meta='1.1.0',extra=None,corrupt=False):
        files={'VERSION.json':json.dumps(dict(app='polar-simulation-manager',version=meta)).encode(),
               'app/PolarSim.exe':b'executable','Install.ps1':b'install','SafeStart.ps1':b'start','SafeStop.ps1':b'stop'}
        if extra:files[extra]=b'data'
        manifest={n:hashlib.sha256(v).hexdigest() for n,v in files.items()}
        if corrupt:manifest['app/PolarSim.exe']='0'*64
        p=tmp_path/'update.zip'
        with zipfile.ZipFile(p,'w') as z:
            for n,v in files.items():z.writestr('PolarSim-Portable-Windows-x64/'+n,v)
            z.writestr('PolarSim-Portable-Windows-x64/PACKAGE_SHA256.json',json.dumps(manifest))
        return p
    assert inspect_archive(package(),current='1.0.0')['version']=='1.1.0'
    with pytest.raises(ValueError):inspect_archive(package(),current='1.1.0')
    for bad in ['data/chunks.npz','DATA/chunks.npz','../escape','versions/app.exe','portable.json']:
        with pytest.raises(ValueError):inspect_archive(package(extra=bad),current='1.0.0')
    with pytest.raises(ValueError):inspect_archive(package(corrupt=True),current='1.0.0')

@pytest.mark.parametrize('language',['python','matlab'])
@pytest.mark.parametrize('mode',['embedded','csv'])
def test_ber_export_qpsk_and_coverage(language,mode):
    raw=dict(metric='ber',title='BER',axes=dict(xmin=0,xmax=3,ymin=1e-6,ymax=1,yscale='log',xaxis='es_qpsk'),
        curves=[dict(id='a',label='A',N=16,payload=8,points=[dict(snr=2,ebn0=2,fer=.025,ber=.025,
            ci=[.025,.025],ci_known=False,frames=100,errors=20,bit_errors=20,bit_total=800)])])
    normalized=snapshot(raw);p=normalized['curves'][0]['points'][0]
    assert p['esn0_qpsk']==2 and p['esn0']==pytest.approx(-1.01029995664)
    assert normalized['axes']['metric']=='ber' and not p['ci_known']
    result=export_code(dict(language=language,data_mode=mode,snapshot=raw))[0]
    if mode=='csv':
        with zipfile.ZipFile(io.BytesIO(result)) as z:
            rows=list(csv.DictReader(io.StringIO(z.read('plot_data.csv').decode('utf-8-sig'))))
            assert rows[0]['BER']=='0.025' and rows[0]['FER']=='' and rows[0]['bit_total']=='800'
    else:assert b'BER' in result and b'QPSK' in result

def test_web_update_upload_session_and_version_check(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from polar_sim.web import create_app
    from polar_sim import update_service
    app=create_app(tmp_path/'data',start_engine=False)
    monkeypatch.setattr(update_service,'install_root',lambda:tmp_path)
    files={'VERSION.json':json.dumps(dict(app='polar-simulation-manager',version='9.0.0')).encode(),
        'app/PolarSim.exe':b'test only','Install.ps1':b'install','SafeStart.ps1':b'start','SafeStop.ps1':b'stop'}
    manifest={n:hashlib.sha256(v).hexdigest() for n,v in files.items()};stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as z:
        for n,v in files.items():z.writestr('PolarSim-v9.0.0-Portable-Windows-x64/'+n,v)
        z.writestr('PolarSim-v9.0.0-Portable-Windows-x64/PACKAGE_SHA256.json',json.dumps(manifest))
    with TestClient(app) as client:
        token=json.loads((tmp_path/'data/first_login.json').read_text(encoding='utf-8'))['setup_token']
        assert client.post('/api/auth/setup',json=dict(token=token,password='UpdateTest!2026')).is_success
        login=client.post('/api/auth/login',json=dict(password='UpdateTest!2026')).json();client.headers['X-CSRF-Token']=login['csrf']
        assert client.post('/api/updates/apply',json=dict(token='invalid')).status_code==400
        r=client.post('/api/updates/upload',content=stream.getvalue(),headers={'content-type':'application/zip'})
        assert r.is_success,r.text;token=r.json()['token']
        from polar_sim import __version__
        assert r.json()['version']=='9.0.0' and r.json()['current_version']==__version__
        called=[]
        monkeypatch.setattr(update_service,'launch_update',lambda root,path:called.append(path) or dict(started=True))
        assert client.post('/api/updates/apply',json=dict(token=token)).is_success
        assert len(called)==1 and client.post('/api/updates/apply',json=dict(token=token)).status_code==400
        assert not (tmp_path/'data/app').exists()
