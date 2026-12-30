"""Independent waveform identities, noise calibration, optional FEC and durable replay."""
from io import BytesIO
import math
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import numpy as np
import pytest

from polar_sim import waveform_v1 as dsp
from polar_sim import signal_chain_v1 as signal
from polar_sim import signal_codec_v1 as codec
from polar_sim import comparisons, experiments, frame_archive, measurements
from polar_sim.backup_service import capture, pack, restore
from polar_sim.decoder import run_chunk
from polar_sim.generator import generate
from polar_sim.matrix_code import encode_message
from polar_sim.model import normalize_config
from polar_sim.program_import import install
from polar_sim.results import task_statistics
from polar_sim.store import Store
from polar_sim.web import create_app
from test_accounts import setup, post


ROOT=Path(__file__).resolve().parents[1]
EXAMPLES=ROOT/'examples/programs'


def options(wave='ofdm',mod='qpsk',channel='iq_awgn',**kw):
    return dict(source_bits=128,snrs=[1.5],waveform=dict(model=wave,parameters=dict(modulation=mod)),
           channel=dict(model=channel),chunk_size=17,batch_size=7,max_frames=29,adaptive=False,
           seed='9223372036854775807',**kw)


@pytest.mark.parametrize('wave',signal.WAVEFORMS)
@pytest.mark.parametrize('mod',dsp.BITS)
def test_roundtrip_and_noise_free_symbols(wave,mod):
    code=signal.uncoded(197)
    cfg=normalize_config(dict(options(wave,mod,'iq_loopback'),source_bits=197,decoder='hard_bits'),[code])
    trace={}
    draw=signal.build_sampler(cfg,code,0,7,119,trace=trace)
    llr=draw(0,7)
    assert np.all(llr>0)
    assert trace['source'].any() and np.array_equal(trace['source'],trace['bits'])
    assert np.array_equal(trace['llr']<0,trace['source'])
    assert np.allclose(trace['estimated'],trace['reference'],atol=1e-12,rtol=0)
    assert trace['wave_outputs']['evm_pct'].max()<1e-9
    assert np.max(trace['wave_outputs']['ser'])==0
    assert np.max(trace['channel_outputs']['noise_power'])==0
    assert trace['tx'].shape==(7,cfg['channel']['geometry']['samples'])
    left={k:v.copy() for k,v in trace.items() if isinstance(v,np.ndarray)}
    draw(0,3)
    for k,v in left.items():
        np.testing.assert_array_equal(v[:3],trace[k])


def test_explicit_finite_sums_and_chirp_prefix():
    n=7
    rng=np.random.default_rng(37)
    x=rng.normal(size=(4,n))+1j*rng.normal(size=(4,n))
    c1,c2=.037,-.012
    m=np.arange(n)
    pos=np.arange(-3,n)[:,None]
    matrix=np.exp(2j*np.pi*(c1*pos**2+c2*m**2+pos*m/n))/math.sqrt(n)
    params=dict(size=n,c1=c1,c2=c2)
    expected=x@matrix.T
    actual=dsp.transform('afdm',x,params)
    assert np.allclose(actual,expected[:,3:],atol=1e-12)
    assert np.allclose(actual[:,-3:]*dsp.prefix_phase('afdm',params,3),expected[:,:3],atol=1e-12)
    grid=x.T
    # Independent ISFFT followed by a per-slot OFDM modulator.
    dft=lambda n:np.exp(-2j*np.pi*np.outer(np.arange(n),np.arange(n))/n)/np.sqrt(n)
    tf=dft(n)@grid@dft(4).conj().T
    time=dft(n).conj().T@tf
    otfs=dsp.transform('otfs',x.reshape(1,-1),dict(size=n,slots=4))
    assert np.allclose(otfs,time.T.reshape(1,-1),atol=1e-12)
    assert np.allclose(dsp.transform('ofdm',x,dict(size=n)),x@dft(n).conj(),atol=1e-12)


@pytest.mark.parametrize('wave',['ofdm','otfs','afdm'])
def test_equalizer_recovers_two_paths(wave):
    bits=np.random.default_rng(77).integers(0,2,size=(5,128),dtype=np.uint8)
    params=dict(size=8,modulation='qam16',prefix=4)
    if wave=='otfs':params['slots']=4
    if wave=='afdm':params.update(c1=.03,c2=.076)
    shape=dsp.layout(wave,128,params)
    tx,ref=dsp.transmit(bits,wave,params,shape)
    for delay in [1,2,3,4]:
        y,side,_=dsp.propagate(tx,'iq_echo',dict(delay=delay,echo=.8,offset=.019),0.,None,None)
        llr,symbols=dsp.receive(y,side,wave,params,shape)
        assert np.allclose(symbols,ref,atol=1e-11,rtol=0)
        assert np.array_equal(llr<0,bits)


def test_gray_energy_and_ebn0_calibration():
    for mod,b in dsp.BITS.items():
        binary=np.arange(2**b)[:,None]>>np.arange(b-1,-1,-1)&1
        signal_points=dsp.map_bits(binary,mod)
        assert abs(np.mean(np.abs(signal_points)**2)-1)<1e-14
        assert len(np.unique(signal_points))==2**b
        assert np.array_equal(dsp.soft_bits(signal_points,np.ones((len(binary),1)),mod)<0,binary)
    code=signal.uncoded(128)
    for mod in ('bpsk','qpsk'):
        cfg=normalize_config(dict(options('single_carrier',mod),decoder='hard_bits',snrs=[2.],
                                  batch_size=512,chunk_size=512,max_frames=512),[code])
        errors=0
        for i in range(6):
            result=run_chunk('check',code,cfg,0,i,512,512*i)
            errors+=result['bit_errors']
        actual=errors/(512*128*6)
        assert abs(actual-.5*math.erfc(math.sqrt(10**.2)))<.0017


def test_batch_encoder_matches_single_reference_and_crc():
    rng=np.random.default_rng(77)
    for body in [dict(N=64,payload=24,crc=dict(width=8,polynomial='0x107')),
                 dict(N=64,payload=32,systematic=True,bit_reversal=True),
                 dict(N=64,payload=16,family='pac',pac_generator=[1,0,1,1,0,1,1]),
                 dict(design='ldpc_ira',parameters=dict(length=72,dimension=32))]:
        c=generate(body)
        raw=rng.integers(0,2,(12,c['payload']),dtype=np.uint8)
        msg=codec.append_crc(raw,c.get('crc'))
        if c.get('crc'):
            for row in msg:
                p=int(''.join(map(str,row)),2)
                while p>=256:p^=0x107<<(p.bit_length()-9)
                assert not p
        expected=encode_message(c,msg)
        assert np.array_equal(codec.build(c)(raw),expected)
        cfg=options('otfs','qam16','iq_loopback')
        cfg.pop('source_bits')
        cfg.update(decoder='ldpc_minsum' if c['family']=='ldpc' else 'scl_fast',list_size=1)
        config=normalize_config(cfg,[c])
        result=run_chunk('check',c,config,0,2,12,34)
        assert result['bit_errors']==result['errors']==0 and result['bit_total']==12*c['payload']


@pytest.mark.parametrize('coded,decoder',[(False,'hard_bits'),(True,'scl_fast'),(True,'hard_bits')])
def test_archive_backup_and_rebuild(tmp_path,coded,decoder):
    store=Store(tmp_path)
    cfg=options('afdm','qam64','iq_echo',timing=dict(warmup=1,repeats=2))
    codes=[]
    if coded:
        cfg.pop('source_bits')
        c=store.import_codes(generate(dict(N=128,payload=32)))[0]
        codes.append(c['code_hash'])
    cfg['decoder']=decoder
    experiment=dict(name='Baseband',code_ids=codes,config=cfg,start=False)
    preview=experiments.create(store,experiment,preview=True)
    assert preview['tasks_count']==1 and not store.sequences()
    seq=experiments.create(store,dict(experiment,plan_hash=preview['plan_hash']))
    [task]=store.get_sequence(seq['id'])['tasks']
    for i,n in enumerate([17,12]):
        r=run_chunk(task['id'],task['codes'][0],task['config'],0,i,n,i*17)
        store.commit(task,r)
    job=store.status(task['id'],'completed')
    values=task_statistics(job)['points'][0]['metrics']
    assert values['waveform.time_us']['value']>0 and values['waveform.time_us']['frames']==29
    assert ('decoder.time_us' in values)==(decoder!='hard_bits')
    if decoder=='hard_bits':
        assert values['BER']['value']==pytest.approx(values['waveform.pre_ber']['value'])
    import csv,io
    row=next(csv.DictReader(io.StringIO(store.csv_bytes([job]).decode('utf-8-sig'))))
    assert row['bit_reference']==('transmitted_bits' if decoder=='hard_bits' else 'payload')
    assert float(row['sample_snr_db'])==pytest.approx(1.5+10*math.log10((32 if coded else 128)/36))
    assert job['points'][0]['bit_total']==29*(128 if decoder=='hard_bits' else 32)
    assert not store.reload()['errors']
    assert store.audit_task(job['id'],'full')['chunks']==2
    frame_archive.archive_task(store,job['id'],'statistics')
    restored=restore(store,pack(store,capture(store,[seq['id']])[0]))['restored'][0]['tasks'][0]
    assert [c['code_hash'] for c in store.codes()]==codes
    for t in (job,restored):
        rebuilt=frame_archive.restore_task(store,t['id'])
        assert task_statistics(rebuilt)['points'][0]['metrics']==values
        assert store.audit_task(t['id'],'full')['chunks']==2


def test_comparison_same_stream_alignment_and_mismatch(tmp_path):
    store=Store(tmp_path)
    cfg=options()
    cfg.pop('waveform')
    cfg.pop('adaptive')
    variants=[dict(waveform=dict(model=x)) for x in ['ofdm','otfs','afdm']]
    body=dict(axis='waveform',common=cfg,variants=variants,metrics=['FER','waveform.papr_db'],start=False,fairness='paired')
    preview=comparisons.create(store,body,preview=True)
    assert preview['comparison']['identical_streams'] and not preview['invalid_metrics']
    variants[1]['waveform']['parameters']={'prefix':0}
    with pytest.raises(ValueError,match='同流'):
        comparisons.create(store,body)
    seq=comparisons.create(store,dict(body,fairness='seed'))
    assert not seq['comparison']['identical_streams']
    assert len(comparisons.series_data(store,[seq['id']])['series'])==3


def test_api_trace_and_validation(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        for lang in ['en','zh-CN']:
            page=client.get('/api/signals/contract?lang='+lang)
            assert page.status_code==200 and 'propagate(' in page.text and 'iq-v1' in page.text
            assert '/api/signals/contract?lang='+lang in client.get('/help?lang='+lang).text
        cfg=options('ofdm','qam16','iq_echo')
        experiment=dict(task_type='statistics',config=cfg,start=False)
        trace=post(client,'signals/trace',experiment=experiment)
        assert len(trace['samples']['estimated'])==128 and trace['noise_variance']>0
        task=post(client,'experiments',**experiment)
        assert not app.state.store.codes()
        job=app.state.store.get_sequence(task['id'])['tasks'][0]
        assert post(client,'signals/trace',task_id=job['id'])==trace
        payload=client.post('/api/signals/trace.npz',json=dict(task_id=job['id'])).content
        with np.load(BytesIO(payload),allow_pickle=False) as data:
            assert data['tx'].dtype==np.complex128 and data['tx'].shape==(4,36)
            assert data['llr'].shape==(4,128) and int(data['seed'])==2**63-1
            assert (data['source']==data['bits']).all()
        assert post(client,'programs/preview',kind='waveform',task_id=job['id'])['visualization']['type']=='html'
        for invalid in [dict(waveform={'model':'ofdm','parameters':{'prefix':0}}),
                        dict(channel={'model':'rayleigh'}),dict(waveform=None),
                        dict(decoder='scl_fast'),dict(waveform={'model':'single_carrier'}),
                        dict(channel={'model':'iq_echo','parameters':{'delay':5}}),
                        dict(source_bits=16384,chunk_size=1000,batch_size=1000,max_frames=1000)]:
            r=client.post('/api/experiments/preview',json=dict(config=dict(cfg,**invalid)))
            assert r.status_code==400,(invalid,r.text)


def test_custom_iq_chain_and_rejection(tmp_path,monkeypatch):
    monkeypatch.setenv('POLARSIM_PROGRAM_DIR',str(tmp_path/'programs'))
    example=EXAMPLES/'waveform/bpsk_iq_demo/1.0.0'
    bad=tmp_path/'bad'
    shutil.copytree(example,bad)
    module=bad/'program.py'
    module.write_text(module.read_text(encoding='utf8').replace('4.*aligned.real','-4.*aligned.real'),encoding='utf8')
    with pytest.raises(ValueError,match='回环'):install(bad,verify_in_process=True)
    for location in (example,EXAMPLES/'channel/iq_noise_demo/1.0.0'):
        report=install(location,verify_in_process=True)
        assert {'complex128_iq','determinism','performance','batch_prefix','visualization'}<=set(report['checks'])
    code=signal.uncoded(312)
    config=normalize_config(dict(waveform=dict(model='bpsk_iq_demo',version='1.0.0'),
                       channel=dict(model='iq_noise_demo',version='1.0.0'),
                       decoder='hard_bits',snrs=[1],batch_size=16,chunk_size=64),[code])
    result=run_chunk('custom',code,config,0,0,37)
    measurements.finalize(result)
    assert result['measurements']['waveform.swing']['n']==37
    assert result['measurements']['channel.noise']['n']==37
    assert result['bit_total']==37*312

def test_sample_snr_axis_and_exports():
    from polar_sim import plot_export
    from polar_sim.channels import sample_offset
    channel=signal.combine(None,dict(model='ofdm',parameters=dict(modulation='qam16')),125)
    # 125 data bits, 3 filler bits, 32 symbols in 2 blocks each with a 2-sample CP.
    x=1.5+10*math.log10(125/36)
    raw=dict(axes=dict(xmin=-2,xmax=10,ymin=1e-5,ymax=1,xaxis='sample'),
             curves=[dict(N=125,payload=125,channel=channel,points=[dict(snr=x,ebn0=1.5,fer=.3,ci=[.1,.6])])])
    data=plot_export.snapshot(raw)
    assert data['curves'][0]['points'][0]['sample_snr']==pytest.approx(x)
    assert 'I/Q sample SNR' in plot_export.python_code(data,'embedded')
    assert 'I/Q sample SNR' in plot_export.matlab_code(data,'csv')
    assert 'sample_snr_db' in str(plot_export.data_csv(data))
    raw['curves'][0]['points'][0]['snr']=1.5
    with pytest.raises(ValueError,match='换算'):plot_export.snapshot(raw)
    raw['curves'][0]['channel']=signal.combine(dict(model='iq_loopback'),dict(model='single_carrier'),125)
    with pytest.raises(ValueError,match='采样信噪比'):plot_export.snapshot(raw)
    assert sample_offset(None,128,64)==pytest.approx(-10*math.log10(2))
    assert sample_offset(dict(modulation='qpsk'),128,64)==0
    assert sample_offset(dict(sampler='plugin_v1'),128,64) is None

@pytest.mark.parametrize('lang',['zh-CN','en'])
def test_documented_experiments(tmp_path,lang):
    import json,re
    store=Store(tmp_path)
    guide=(ROOT/f'WAVEFORMS.{lang}.md').read_text('utf-8')
    examples=re.findall(r'```json\n(.*?)\n```',guide,re.S)
    assert len(examples)==2
    for i,example in enumerate(examples):
        body=json.loads(example)
        preview=experiments.create(store,body,preview=True)
        assert not preview['invalid_metrics']
        seq=experiments.create(store,dict(body,plan_hash=preview['plan_hash']))
        tasks=store.get_sequence(seq['id'])['tasks']
        assert len(tasks)==(3 if i==0 else 9)
        for task in tasks:
            assert task['config']['channel']['geometry']['samples']==(36 if i==0 else 72)
        code,cfg,data=experiments.trace(store,{'task_id':tasks[0]['id']})
        assert data['tx'].shape==(4,36 if i==0 else 72)
