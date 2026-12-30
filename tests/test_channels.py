"""Independent RF statistics, physical LLRs, actual SCL and legacy preservation."""
import ast,csv,hashlib,io,json,math,zipfile
from copy import deepcopy
from pathlib import Path
import numpy as np
import pytest
from scipy.special import ndtr
from scipy.stats import kstest
from fastapi.testclient import TestClient
from polar_sim.channels import normalize_channel,channel_key,channel_metadata
from polar_sim.fading_v1 import FadingStream,SAMPLER_SHA256
from polar_sim.decoder import run_chunk,SclFast
from polar_sim.generator import generate
from polar_sim.matrix_code import encode_message
from polar_sim.model import normalize_config
from polar_sim.store import Store
from polar_sim.engine import Engine,Sequence
from polar_sim.web import create_app
from polar_sim.plot_export import export_code
from test_dev_core import auth

MODELS=['rayleigh','rician','shadowed_rician','nakagami']


@pytest.mark.parametrize('model',MODELS)
@pytest.mark.parametrize('fading',['frame','symbol','block'])
def test_structure_tail_blocks_and_batch_independence(model,fading):
    raw=dict(model=model,fading=fading)
    if fading=='block':raw['block_symbols']=3
    ch=normalize_channel(raw,16)
    a=FadingStream(452,2,7);g=a.magnitudes(ch,30,16)
    assert g.shape==(30,1 if fading=='frame' else 16)
    if fading=='block':
        assert np.all(g[:,:3]==g[:,[0]]) and np.all(g[:,12:15]==g[:,[12]])
        assert np.any(g[:,0]!=g[:,3]) and np.any(g[:,12]!=g[:,15])
    if fading=='symbol':assert np.any(g[:,0]!=g[:,1])
    assert np.any(g[0]!=g[1])
    complete=FadingStream(123,3,8).llr(ch,30,16,.5,2)
    b=FadingStream(123,3,8)
    partitioned=np.concatenate([b.llr(ch,7,16,.5,2),b.llr(ch,1,16,.5,2),b.llr(ch,22,16,.5,2)])
    np.testing.assert_array_equal(complete,partitioned)


@pytest.mark.parametrize('raw',[dict(model='rayleigh'),dict(model='rician',K_dB=7),
    dict(model='shadowed_rician',K_dB=3,m=.7),dict(model='shadowed_rician',K_dB=10,m=.01),dict(model='nakagami',m=.5),dict(model='nakagami',m=3)])
def test_normalized_power_and_independent_analytical_laplace_transform(raw):
    ch=normalize_channel(raw,2);p=FadingStream(983,0,0).magnitudes(ch,300000,2).ravel()**2
    assert abs(p.mean()-1)<6*p.std()/math.sqrt(p.size)
    for t in (.1,1,3):
        if ch['model']=='nakagami':expected=(1+t/ch['m'])**(-ch['m'])
        elif ch['model']=='rayleigh':expected=1/(1+t)
        else:
            k=10**(ch['K_dB']/10);s=1/(k+1);omega=k/(k+1)
            expected=math.exp(-omega*t/(1+s*t))/(1+s*t) if ch['model']=='rician' else (1+omega*t/(ch['m']*(1+s*t)))**(-ch['m'])/(1+s*t)
        values=np.exp(-t*p)
        assert abs(values.mean()-expected)<6*values.std()/math.sqrt(p.size)+1e-5
    if ch['model']=='rayleigh':assert kstest(p,'expon').pvalue>1e-5
    if ch['model']=='nakagami':assert kstest(p,'gamma',args=(ch['m'],0,1/ch['m'])).pvalue>1e-5


def test_limit_relations_and_no_per_frame_power_renormalization():
    def powers(model,**kw):return FadingStream(819,0,0).magnitudes(normalize_channel(dict(model=model,**kw),2),100000,2).ravel()**2
    ray=powers('rayleigh');nak=powers('nakagami',m=1)
    for x in (.1,1,3):
        expected=1-math.exp(-x)
        assert abs(np.mean(ray<=x)-expected)<.006 and abs(np.mean(nak<=x)-expected)<.006
    rice=powers('rician',K_dB=60);assert np.max(abs(rice-1))<.012
    shadow=powers('shadowed_rician',K_dB=-60,m=.5)
    assert np.max(abs(shadow-ray))<.04
    assert ray.std()>.9 and ray.min()<1e-4  # Deep fades must survive normalization.


def test_physical_conditional_llr_mean_variance_and_zero_gain():
    ch=normalize_channel(dict(model='rayleigh',fading='symbol'),4)
    rate,rho=.375,1.8;stream=FadingStream(811,0,0)
    g=np.array([[0.,.02,.5,2.]])
    stream.magnitudes=lambda *args:g
    actual=2*rate*stream.llr(ch,200000,4,rate,rho)
    expected_mean=4*rate*rho*g[0]**2;expected_var=8*rate*rho*g[0]**2
    assert np.all(actual[:,0]==0)
    np.testing.assert_allclose(actual.mean(axis=0),expected_mean,atol=.03)
    np.testing.assert_allclose(actual.var(axis=0),expected_var,rtol=.015,atol=1e-12)


@pytest.mark.parametrize('snr',[-2,3,10])
def test_uncoded_coherent_rayleigh_bpsk_ber_matches_theory(snr):
    rho=10**(snr/10);ch=normalize_channel(dict(model='rayleigh',fading='symbol'),2)
    llr=FadingStream(920,0,0).llr(ch,250000,2,1,rho)
    expected=.5*(1-math.sqrt(rho/(1+rho)))
    assert abs(np.mean(llr<0)-expected)<6*math.sqrt(expected*(1-expected)/llr.size)


@pytest.mark.parametrize('raw',[
    [],dict(model='unknown'),dict(model='rayleigh',K_dB=1),dict(model='rayleigh',m=1),
    dict(model='awgn',fading='frame'),dict(model='rayleigh',fading='time'),dict(model='rayleigh',doppler=10),
    dict(model='rician',K_dB=True),dict(model='rician',K_dB='nan'),dict(model='rician',K_dB=61),
    dict(model='nakagami',m=.4),dict(model='shadowed_rician',m=0),dict(model='nakagami',m=1001),
    dict(model='rayleigh',csi='estimated'),dict(model='rayleigh',modulation='qam16'),
    dict(model='rayleigh',fading='block',block_symbols=17),dict(model='rayleigh',fading='block',block_symbols=0),
    dict(model='rayleigh',block_symbols=2),dict(model='rayleigh',sampler_sha256='0'*64)])
def test_invalid_and_unimplemented_conditions_rejected(raw):
    with pytest.raises(ValueError):normalize_channel(raw,16)


def test_canonical_equivalence_legacy_config_and_source_binding():
    assert normalize_channel(dict(model='awgn'),16) is None
    assert normalize_channel(dict(model='rayleigh',fading='block',block_symbols=1),16)==normalize_channel(dict(model='rayleigh',fading='symbol'),16)
    assert normalize_channel(dict(model='rayleigh',fading='block',block_symbols=16),16)==normalize_channel(dict(model='rayleigh'),16)
    assert hashlib.sha256(Path('polar_sim/fading_v1.py').read_bytes()).hexdigest()==SAMPLER_SHA256
    c=generate(dict(N=16,payload=8));cfg=normalize_config(dict(snrs=[0]),[c])
    assert 'channel' not in cfg and normalize_config(dict(snrs=[0],channel=dict(model='awgn')),[c])==cfg
    historical=normalize_channel(dict(model='rician'),16);historical['sampler_sha256']='a'*64
    assert channel_metadata(historical,16)['sampler_sha256']=='a'*64
    with pytest.raises(ValueError):normalize_channel(historical,16)


@pytest.mark.parametrize('model',MODELS)
@pytest.mark.parametrize('family,systematic,bit_reversal',[('polar',False,False),('pac',True,True),('ebch',False,True)])
def test_actual_native_fer_ber_diagnostics_and_batch_size_independence(model,family,systematic,bit_reversal):
    c=generate(dict(N=32,payload=8,family=family,ebch_distance=8,crc=dict(width=3,polynomial='0xb'),systematic=systematic,bit_reversal=bit_reversal))
    cfg=normalize_config(dict(snrs=[-2],seed='4821',list_size=8,chunk_size=61,batch_size=7,channel=dict(model=model,fading='block',block_symbols=5)),[c])
    a=run_chunk('test',c,cfg,0,4,61);b=run_chunk('test',c,dict(cfg,batch_size=61),0,4,61)
    for key in ('packed','packed_bit_errors'):np.testing.assert_array_equal(a[key],b[key])
    for field in a['scl_records'].dtype.names:np.testing.assert_array_equal(a['scl_records'][field],b['scl_records'][field])
    assert a['scl_frames']==a['ber_frames']==61 and a['bit_total']==61*c['payload']
    assert a['scl_errors']==a['errors']==a['scl_pruned']+a['scl_competition']


def test_all_zero_symmetry_and_final_list_true_channel_likelihood():
    c=generate(dict(N=8,payload=4));ch=normalize_channel(dict(model='shadowed_rician',K_dB=2,m=.4,fading='symbol'),8)
    llr=FadingStream(62,0,0).llr(ch,100,8,.5,.8);physical=llr*1.
    decoder=SclFast(c,16);fer,bits,diag,scores=decoder.diagnostics(llr)
    messages=np.asarray([[i>>j&1 for j in range(4)] for i in range(16)],dtype=np.uint8)
    words=encode_message(c,messages)
    # L=16 retains the full (8,4) codebook; independent exhaustive ML comparison.
    best=-(words@physical.T).min(axis=0)
    assert np.count_nonzero(fer)>10
    np.testing.assert_allclose(scores[fer,3],best[fer],atol=1e-10)
    assert np.all(diag[:,0]!=1)
    # Conditional channel symmetry for every message, with perfect CSI.
    for word in words:
        flipped=llr*(1-2*word.astype(float))
        np.testing.assert_allclose(-(words@flipped.T)+word@flipped.T, -((words^word)@llr.T),atol=1e-10)


def test_legacy_awgn_noise_and_diagnostic_results_exact():
    c=generate(dict(N=32,payload=13,family='pac',systematic=True,bit_reversal=True,crc=dict(width=3,polynomial='0xb')))
    cfg=normalize_config(dict(snrs=[1.2],seed='687',list_size=8,chunk_size=41,batch_size=5,rng_snr_index=3),[c])
    original=np.random.default_rng(687+3*10**12+2);rho=10**(1.2/10)
    llr=2*rho*(1+original.normal(size=(41,32))/np.sqrt(2*(13/32)*rho))
    flags,bits,_,_=SclFast(c,8).diagnostics(llr)
    result=run_chunk('legacy',c,cfg,0,2,41)
    np.testing.assert_array_equal(result['packed'],np.packbits(flags,bitorder='little'))
    np.testing.assert_array_equal(result['packed_bit_errors'],bits)


def test_recovery_budget_truncation_and_immutable_samples(tmp_path):
    store=Store(tmp_path);c=store.import_codes(generate(dict(N=16,payload=8)))[0];seq=store.create_sequence('Fading resume')
    t=store.create_batch(seq['id'],[c['code_hash']],[4],dict(snrs=[-1],seed='12',adaptive=False,max_frames=24,chunk_size=8,batch_size=3,channel=dict(model='rayleigh')),start=True)[0]
    store.status(t['id'],'running');engine=Engine(store);context=Sequence(store.get_task(t['id']),2);engine.contexts[t['id']]=context
    r0=context.reserve();r1=context.reserve();data=[run_chunk(t['id'],c,t['config'],0,x[1],x[2]) for x in (r0,r1)]
    context.receive(data[0],store);preserved={p:p.read_bytes() for p in store.task_dir(t['id']).joinpath('chunks').iterdir()}
    doc=deepcopy(store.get_task(t['id'])['document']);engine.update_budgets(t['id'],dict(budget=dict(max_frames=11)))
    context.receive(data[1],store);current=store.get_task(t['id']);assert current['total_frames']==11 and current['points'][0]['scl_frames']==11
    assert current['document']==doc and all(p.read_bytes().startswith(b) for p,b in preserved.items())
    resumed=Store(tmp_path);assert not resumed.file_errors;resumed.audit_task(t['id'])
    assert resumed.get_task(t['id'])['total_frames']==11


def test_web_multichannel_preview_groups_exports_and_old_csv(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        headers=auth(client,app);store=app.state.store;c=store.import_codes(generate(dict(N=16,payload=8)))[0];seq=store.create_sequence('RF channels')
        body=dict(code_ids=[c['code_hash']],list_sizes=[2,4],channels=[dict(model='awgn'),dict(model='rayleigh'),dict(model='rician',K_dB=4)],
            config=dict(snrs=[0,1],seed='452',adaptive=False,max_frames=8,chunk_size=8,batch_size=3),start=False)
        endpoint='/api/sequences/'+seq['id']+'/tasks/'
        plan=client.post(endpoint+'preview',json=body,headers=headers);assert plan.status_code==200
        assert len(plan.json()['tasks'])==12 and not store.tasks()
        tasks=client.post(endpoint+'batch',json=body,headers=headers).json();assert len(tasks)==12
        for t in tasks:store.commit(t,run_chunk(t['id'],c,t['config'],0,0,8))
        curves=client.get('/api/plot-curves',params=dict(sequences=seq['id'])).json()
        assert len(curves)==6 and len({v['id'] for v in curves})==6 and all(len(v['points'])==2 for v in curves)
        assert all(' · ' in v['channel_label'] for v in curves if v['channel'])
        csv_bytes=store.csv_bytes([store.get_task(t['id']) for t in tasks]);rows=list(csv.DictReader(io.StringIO(csv_bytes.decode('utf-8-sig'))))
        assert {r['channel_model'] for r in rows}=={'awgn','rayleigh','rician'}
        imported=client.post('/api/plots/import-csv',json=dict(csv=csv_bytes.decode('utf-8-sig')),headers=headers)
        assert imported.status_code==200 and len(imported.json())==6
        legacy='label,L,EbN0_dB,FER\nold,2,0,.1\n';old=client.post('/api/plots/import-csv',json=dict(csv=legacy),headers=headers)
        assert old.status_code==200 and old.json()[0]['channel'] is None
        assert client.post(endpoint+'batch',json=body,headers=headers).status_code==400
        bad=deepcopy(body);bad['config']['channel']=dict(model='rayleigh')
        assert client.post(endpoint+'preview',json=bad,headers=headers).status_code==400
        bad=deepcopy(body);bad['channels']=[dict(model='rayleigh'),dict(model='rayleigh',fading='block',block_symbols=16)]
        assert client.post(endpoint+'preview',json=bad,headers=headers).status_code==400
        for language in ('python','matlab'):
            for mode in ('embedded','csv'):
                snap=dict(title='RF',axes=dict(xmin=-1,xmax=2,ymin=1e-5,ymax=1,yscale='log'),curves=curves)
                content,_,_=export_code(dict(language=language,data_mode=mode,snapshot=snap))
                if mode=='csv':
                    with zipfile.ZipFile(io.BytesIO(content)) as z:
                        script=z.read('plot.py' if language=='python' else 'polarsim_plot.m').decode()
                        exported=list(csv.DictReader(io.StringIO(z.read('plot_data.csv').decode('utf-8-sig'))))
                        assert len({r['channel_id'] for r in exported})==3
                else:script=content.decode()
                assert 'channel' in script
                if language=='python':ast.parse(script)
                else:assert 'eval(' not in script
        # Deep fading can cause several bit errors per erroneous frame. BER
        # counts must not be rejected by the FER errors<=frames rule.
        ber=deepcopy(curves)
        for curve in ber:
            for p in curve['points']:p.update(fer=p['ber'],ci=[p['ber'],p['ber']],frames=p['ber_frames'],errors=p['bit_errors'])
        content,_,_=export_code(dict(language='python',data_mode='csv',snapshot=dict(title='BER',metric='ber',axes=dict(xmin=-1,xmax=2,ymin=1e-5,ymax=1,yscale='log'),curves=ber)))
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            text=z.read('plot_data.csv').decode('utf-8-sig');assert 'BER' in text
            imported=client.post('/api/plots/import-csv',json=dict(csv=text),headers=headers)
            assert imported.status_code==200 and len(imported.json())==6
        response=client.post('/api/sequences/'+seq['id']+'/export-selected',json=dict(task_ids=[t['id'] for t in tasks],format='zip'),headers=headers)
        with zipfile.ZipFile(io.BytesIO(response.content)) as z:assert len([n for n in z.namelist() if n.endswith('.csv')])==7
