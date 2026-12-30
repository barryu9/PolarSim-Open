"""Physical I/Q, temporal covariance, cluster confidence and exact resume."""
import csv, hashlib, io, json, math
from copy import deepcopy
from pathlib import Path
import numpy as np
import pytest
from scipy.special import ndtr, j0
from polar_sim.channels import normalize_channel, channel_label, channel_csv
from polar_sim.fading_v2 import ChannelStream, modulate, coherent_llr, frequencies, SAMPLER_SHA256
from polar_sim.decoder import run_chunk
from polar_sim.generator import generate
from polar_sim.model import normalize_config, point_summary
from polar_sim.temporal_stats import consume, validate_state, confidence
from polar_sim.store import Store
from polar_sim.engine import Sequence
from polar_sim.engine import Engine
from fastapi.testclient import TestClient
from polar_sim.web import create_app
from polar_sim.plot_export import export_code
from test_dev_core import auth
import ast, zipfile


def channel(model='rayleigh', **params):
    raw=dict(model=model, fading='doppler', symbol_rate_hz=10000, max_doppler_hz=100, episode_frames=7)
    raw.update(params);return normalize_channel(raw, 32)


def test_gray_constellation_likelihood_ratio_for_nonzero_bits():
    bits=np.array([[0,0,0,1,1,1,1,0]],dtype=np.uint8)
    x=modulate(bits,'qpsk');np.testing.assert_allclose(abs(x)**2,1)
    np.testing.assert_array_equal(coherent_llr(x,1,.7,'qpsk')<0,bits)
    h=.3+.8j;y=h*x+np.array([[.1+.2j,-.4+.2j,.2-.3j,.1j]])
    llr=coherent_llr(y,h,.7,'qpsk')
    for i in range(8):
        flipped=bits.copy();flipped[0,i]^=1
        direct=(np.sum(abs(y-h*modulate(flipped,'qpsk'))**2)-np.sum(abs(y-h*x)**2))/.7
        assert llr[0,i]*(1-2*int(bits[0,i]))==pytest.approx(direct)


@pytest.mark.parametrize('modulation',['bpsk','qpsk'])
def test_awgn_physical_llr_and_uncoded_ber(modulation):
    # V2's BPSK helper can be checked directly; ordinary BPSK tasks stay on v1.
    c=dict(model='awgn',modulation=modulation);r=.375;rho=1.2
    a=2*r*ChannelStream(932,0).llr(c,18000,32,r,rho)
    assert abs(a.mean()-4*r*rho)<.025
    assert a.var()==pytest.approx(8*r*rho,rel=.012)
    expected=ndtr(-np.sqrt(2*r*rho));assert abs(np.mean(a<0)-expected)<.003


@pytest.mark.parametrize('model',['awgn','rayleigh','rician','shadowed_rician','nakagami'])
@pytest.mark.parametrize('modulation',['bpsk','qpsk'])
def test_random_access_batch_chunk_invariance(model,modulation):
    c=normalize_channel(dict(model=model,modulation='qpsk'),32) if model=='awgn' else channel(model,modulation=modulation)
    stream=ChannelStream(133,3,5);a=stream.llr(c,21,32,.5,2)
    b=np.concatenate([ChannelStream(133,3,5).llr(c,2,32,.5,2),ChannelStream(133,3,7).llr(c,19,32,.5,2)])
    np.testing.assert_array_equal(a,b)
    stream=ChannelStream(133,3,5)
    np.testing.assert_array_equal(a,np.concatenate([stream.llr(c,9,32,.5,2),stream.llr(c,12,32,.5,2)]))


def test_gaussian_sos_covariance_matches_angular_quadrature():
    c=channel();samples=np.array([ChannelStream(443,0).gains(c,1,32,start_frame=i*7)[0] for i in range(16000)])
    assert np.mean(abs(samples[:,0])**2)==pytest.approx(1,abs=.025)
    for lag in (1,7,19,31):
        empirical=np.mean(samples[:,lag]*samples[:,0].conj())
        expected=np.exp(2j*np.pi*frequencies(c)*lag/c['symbol_rate_hz']).mean()
        assert abs(empirical-expected)<.03
        assert expected.real==pytest.approx(j0(2*np.pi*100*lag/10000),abs=1e-8)
    # Single-frame boundaries do not reset h; independent episode boundaries do.
    c=channel(max_doppler_hz=0)
    g=ChannelStream(73,0).gains(c,8,32)
    np.testing.assert_array_equal(g[:7],np.broadcast_to(g[0],(7,32)))
    assert np.any(g[7]!=g[0])


@pytest.mark.parametrize('model',['rayleigh','rician','shadowed_rician','nakagami'])
def test_temporal_model_exact_one_time_marginal(model):
    c=channel(model);p=np.array([abs(ChannelStream(311,0).gains(c,1,2,start_frame=i*7)[0,0])**2 for i in range(16000)])
    assert p.mean()==pytest.approx(1,abs=.05)
    for t in (.4,1.2):
        if model=='rayleigh':expected=1/(1+t)
        elif model=='nakagami':expected=(1+t/c['m'])**(-c['m'])
        else:
            k=10**(c['K_dB']/10);s=1/(1+k);omega=k/(1+k)
            expected=math.exp(-omega*t/(1+s*t))/(1+s*t) if model=='rician' else (1+omega*t/(c['m']*(1+s*t)))**(-c['m'])/(1+s*t)
        assert np.exp(-t*p).mean()==pytest.approx(expected,abs=.013)


def test_qpsk_pair_shared_gain_and_unit_energy():
    c=normalize_channel(dict(model='rayleigh',modulation='qpsk',fading='symbol'),32)
    a=ChannelStream(79,0);h=a.gains(c,1000,32)
    assert h.shape==(1000,16)
    # Inspect both bit LLR means with the very same fixed complex gain.
    a.gains=lambda *args:np.full((1,16),.5+.7j)
    llr=2*.5*a.llr(c,10000,32,.5,2)
    np.testing.assert_allclose(llr.mean(axis=0),4*.5*2*(.5**2+.7**2),atol=.1)
    assert 'QPSK' in channel_label(normalize_channel(dict(model='awgn',modulation='qpsk'),32))


@pytest.mark.parametrize('raw',[
    dict(model='awgn',modulation='qpsk',fading='doppler'),
    dict(model='rayleigh',fading='doppler',symbol_rate_hz=100,max_doppler_hz=26),
    dict(model='rayleigh',fading='doppler',los_doppler_hz=1),
    dict(model='rayleigh',fading='doppler',sinusoids=31),
    dict(model='rayleigh',fading='doppler',episode_frames=0),
    dict(model='rayleigh',modulation='qpsk',fading='block',block_symbols=17),
    dict(model='rayleigh',modulation='qpsk',max_doppler_hz=1),
    dict(model='nakagami',fading='doppler',temporal_model='gaussian_sos_jakes_quadrature')])
def test_invalid_temporal_config_rejected(raw):
    with pytest.raises(ValueError):normalize_channel(raw,32)


def test_cluster_stat_streaming_and_conservative_confidence():
    flags=np.array(([1]*7+[0]*7)*100,dtype=np.uint8)
    full=consume(None,flags,0,7);state=None
    for i in range(0,len(flags),11):state=consume(state,flags[i:i+11],i,7)
    assert state==full;validate_state(state,len(flags),int(flags.sum()),7)
    interval,relative=confidence(state,int(flags.sum()),len(flags),.05)
    n=200;v=(100-n*.5**2)/(n-1);l=math.log(4*n*(n+1)/.05)
    radius=math.sqrt(2*v*l/n)+7*l/(3*(n-1))
    assert interval==pytest.approx([.5-radius,.5+radius])
    cfg=normalize_config(dict(snrs=[0],channel=channel(),min_frames=1,max_frames=10000),[generate(dict(N=32,payload=16))])
    p=point_summary(int(flags.sum()),len(flags),cfg,10000,state)
    assert p['confidence_basis']=='independent_episode_empirical_bernstein' and p['independent_episodes']==200
    assert p['confidence_sequence'][1]-p['confidence_sequence'][0]>.2
    with pytest.raises(ValueError):consume(state,flags[:1],len(flags)+1,7)


@pytest.mark.parametrize('family,systematic,bit_reversal',[('polar',False,False),('pac',True,True),('ebch',False,True)])
def test_real_native_metrics_random_access_and_sampler_binding(family,systematic,bit_reversal):
    code=generate(dict(N=32,payload=13,crc=dict(width=3,polynomial='0xb'),family=family,systematic=systematic,bit_reversal=bit_reversal,ebch_distance=6))
    cfg=normalize_config(dict(snrs=[-2],seed='72',channel=channel('shadowed_rician',modulation='qpsk'),max_frames=100,min_frames=1,chunk_size=100,batch_size=11),[code])
    a=run_chunk('example',code,cfg,0,0,63,5)
    b=run_chunk('example',code,dict(cfg,batch_size=1),0,0,63,5)
    for key in ('packed','packed_bit_errors'):np.testing.assert_array_equal(a[key],b[key])
    for key in a['scl_records'].dtype.names:np.testing.assert_array_equal(a['scl_records'][key],b['scl_records'][key])
    assert a['ber_frames']==a['scl_frames']==63 and a['scl_errors']==a['errors']
    assert hashlib.sha256(Path('polar_sim/fading_v2.py').read_bytes()).hexdigest()==SAMPLER_SHA256
    assert hashlib.sha256(Path('polar_sim/fading_v1.py').read_bytes()).hexdigest()=='fd60e403a37d7455003d63b23dc7c8ded6bd422f04ff41892b80dd139b09ef70'


def test_partial_episode_budget_truncation_recovery_and_immutable_chunks(tmp_path):
    store=Store(tmp_path);code=store.import_codes(generate(dict(N=32,payload=16)))[0];seq=store.create_sequence('Temporal')
    task=store.create_batch(seq['id'],[code['code_hash']],[4],dict(snrs=[-2],seed='832',adaptive=False,max_frames=23,chunk_size=11,batch_size=3,channel=channel(modulation='qpsk')),start=True)[0]
    context=Sequence(task,2)
    for _ in range(2):
        key,index,count=context.reserve();offset=context.points[key]['frames']+sum(v for k,v in context.reserved[key].items() if k<index)
        result=run_chunk(task['id'],code,task['config'],0,index,count,offset);context.receive(result,store)
    # Commit a partial episode, then restart from raw chunks after corrupting derived state.
    key,index,count=context.reserve();result=run_chunk(task['id'],code,task['config'],0,index,count,22);context.receive(result,store)
    task=store.get_task(task['id']);assert task['points'][0]['temporal']['partial_frames']==2
    raw={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in store.task_dir(task['id']).joinpath('chunks').glob('*')}
    p=deepcopy(task['points'][0]);p.update(frames=0,errors=0);p.pop('temporal');store.update_task(task['id'],points=[p])
    store.audit_task(task['id']);t=store.get_task(task['id']);assert t['points'][0]['frames']==23
    assert all(hashlib.sha256(p.read_bytes()).hexdigest()==h for p,h in raw.items())
    text=store.csv_bytes([t],seq['id']).decode('utf-8-sig')
    # Export contract checked in the HTTP-level tests below if storage has no convenience method.
    assert channel_csv(t['config']['channel'])['episode_frames']==7
    assert t['points'][0]['confidence_frames']==21
    assert next(csv.DictReader(io.StringIO(text)))['channel_modulation']=='qpsk'


def test_live_budget_resize_out_of_order_and_resume_exact_frame_stream(tmp_path):
    store=Store(tmp_path);code=store.import_codes(generate(dict(N=32,payload=16)))[0];seq=store.create_sequence('Budget')
    t=store.create_batch(seq['id'],[code['code_hash']],[4],dict(snrs=[-2],seed='18',adaptive=False,max_frames=44,chunk_size=11,batch_size=3,channel=channel('rician',modulation='qpsk')),start=True)[0]
    store.status(t['id'],'running');engine=Engine(store);context=Sequence(store.get_task(t['id']),3);engine.contexts[t['id']]=context
    reserved=[context.reserve() for _ in range(3)]
    results=[run_chunk(t['id'],code,t['config'],0,index,count,11*index) for _,index,count in reserved]
    assert context.receive(results[2],store)==0
    assert context.receive(results[0],store)==1
    engine.update_budgets(t['id'],dict(budget=dict(max_frames=17)))
    assert context.receive(results[1],store)==1
    p=store.get_task(t['id'])['points'][0];assert p['frames']==17 and p['temporal']['partial_frames']==3
    original=run_chunk(t['id'],code,t['config'],0,0,44,0)
    engine.contexts.clear();engine.update_budgets(t['id'],dict(budget=dict(max_frames=44)))
    t=store.get_task(t['id']);context=Sequence(t,3)
    while (r:=context.reserve()) is not None:
        _,i,n=r;start=context.points[r[0]]['frames']+sum(v for k,v in context.reserved[r[0]].items() if k<i)
        context.receive(run_chunk(t['id'],code,t['config'],0,i,n,start),store)
    p=store.get_task(t['id'])['points'][0]
    assert p['frames']==44 and p['errors']==original['errors'] and p['bit_errors']==original['bit_errors']
    assert p['temporal']==consume(None,np.unpackbits(original['packed'],bitorder='little')[:44],0,7)
    store.audit_task(t['id'],'fast');store.audit_task(t['id'],'full')


def test_temporal_full_verification_rejects_corrupted_second_moment(tmp_path):
    store=Store(tmp_path);code=store.import_codes(generate(dict(N=32,payload=16)))[0];seq=store.create_sequence('Audit')
    t=store.create_batch(seq['id'],[code['code_hash']],[4],dict(snrs=[-2],seed='28',adaptive=False,max_frames=22,chunk_size=22,channel=channel()),start=False)[0]
    store.commit(t,run_chunk(t['id'],code,t['config'],0,0,22,0))
    from legacy_chunks import legacy_files
    legacy_files(store,t['id'])
    marker=store.chunk_marker(t['id'],code['code_hash'],0,0);meta=json.loads(marker.read_text(encoding='utf-8'))
    meta['temporal_after']['sum_squared_errors']+=1;marker.write_text(json.dumps(meta),encoding='utf-8')
    with pytest.raises(ValueError,match='二阶统计'):store.audit_task(t['id'],'full')


def test_http_multimodulation_doppler_exports_and_legacy(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        headers=auth(client,app);store=app.state.store;code=store.import_codes(generate(dict(N=32,payload=16)))[0];seq=store.create_sequence('I/Q')
        body=dict(code_ids=[code['code_hash']],list_sizes=[4],channels=[dict(model='awgn'),dict(model='awgn',modulation='qpsk'),channel('rician',modulation='qpsk',los_doppler_hz=-71)],config=dict(snrs=[-1,1],seed='39',adaptive=False,max_frames=22,chunk_size=22,batch_size=5),start=False)
        endpoint='/api/sequences/'+seq['id']+'/tasks/'
        preview=client.post(endpoint+'preview',json=body,headers=headers);assert preview.status_code==200 and len(preview.json()['tasks'])==6
        assert not store.tasks()
        tasks=client.post(endpoint+'batch',json=body,headers=headers).json()
        for t in tasks:store.commit(t,run_chunk(t['id'],code,t['config'],0,0,22,0))
        curves=client.get('/api/plot-curves',params=dict(sequences=seq['id'])).json();assert len(curves)==3
        temporal=next(c for c in curves if (c['channel'] or {}).get('fading')=='doppler')
        assert temporal['points'][0]['independent_episodes']==3
        text=store.csv_bytes([store.get_task(t['id']) for t in tasks]).decode('utf-8-sig')
        rows=list(csv.DictReader(io.StringIO(text)));assert len(rows)==6
        assert {r['channel_modulation'] for r in rows}=={'bpsk','qpsk'}
        imported=client.post('/api/plots/import-csv',json=dict(csv=text),headers=headers);assert imported.status_code==200 and len(imported.json())==3
        for metric in ('fer','ber'):
            snapshot=deepcopy(curves)
            if metric=='ber':
                for c in snapshot:
                    for p in c['points']:p.update(fer=p['ber'],ci=[p['ber'],p['ber']],frames=p['ber_frames'],errors=p['bit_errors'])
            for language in ('python','matlab'):
                for mode in ('embedded','csv'):
                    content,_,_=export_code(dict(language=language,data_mode=mode,snapshot=dict(title='I/Q',metric=metric,axes=dict(xmin=-2,xmax=2,ymin=1e-5,ymax=1,yscale='log'),curves=snapshot)))
                    if mode=='csv':
                        with zipfile.ZipFile(io.BytesIO(content)) as z:
                            script=z.read('plot.py' if language=='python' else 'polarsim_plot.m').decode()
                            csvrows=list(csv.DictReader(io.StringIO(z.read('plot_data.csv').decode('utf-8-sig'))))
                            assert len(csvrows)==6 and any(r['max_doppler_hz']=='100.0' for r in csvrows)
                            assert all(r['channel_json'] for r in csvrows)
                    else:
                        script=content.decode();assert 'max_doppler_hz' in script and 'los_doppler_hz' in script
                    if language=='python':ast.parse(script)
                    else:assert 'eval(' not in script
