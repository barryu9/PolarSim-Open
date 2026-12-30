"""Optional program combinations and the frozen controlled input adapter."""
import csv
from io import BytesIO, StringIO
import itertools
import json
import numpy as np
import pytest
from fastapi.testclient import TestClient

from polar_sim import comparisons, experiments, frame_archive, pairing, programs, reference_v1, templates
from polar_sim.backup_service import capture, pack, restore
from polar_sim.decoder import run_chunk
from polar_sim.generator import generate
from polar_sim.matrix_code import encode_message
from polar_sim.model import normalize_config
from polar_sim.program_import import install
from polar_sim.results import task_statistics
from polar_sim.signal_chain_v1 import uncoded
from polar_sim.signal_codec_v1 import append_crc
from polar_sim.store import Store
from polar_sim.web import create_app
from test_accounts import post, setup


def direct(**params):
    return dict(model='llr-input',parameters=params)


def options(**opts):
    return dict(dict(snrs=[0],chunk_size=17,batch_size=7,adaptive=False,max_frames=29,
                     seed='9223372036854775807'),**opts)


def raw_receiver(tmp_path,monkeypatch):
    monkeypatch.setenv('POLARSIM_PROGRAM_DIR',str(tmp_path/'programs'))
    draft=tmp_path/'demo'
    draft.mkdir()
    manifest=dict(api=1,kind='decoder',id='raw_decision',batch='numpy-v1',version='1.0.0',
                  max_list_size=1,name='Decisions',families=['x_uncoded'],parameters=[])
    (draft/'manifest.json').write_text(json.dumps(manifest),encoding='utf8')
    for lang in ('zh-CN','en'):
        (draft/f'README.{lang}.md').write_text('Raw bit decisions',encoding='utf8')
    (draft/'program.py').write_text("""
import numpy as np
def build_decoder(code,list_size,parameters):
    def decode(llr):
        bits=np.count_nonzero(llr<0,axis=1).astype(np.uint32)
        return bits>0,bits
    return decode
""",encoding='utf8')
    assert install(draft,verify_in_process=True)['passed']


def test_sixteen_program_combinations(tmp_path,monkeypatch):
    raw_receiver(tmp_path,monkeypatch)
    store=Store(tmp_path/'data')
    code=store.import_codes(generate(dict(N=64,payload=32)))[0]
    for encode,wave,channel,decode in itertools.product((False,True),repeat=4):
        cfg=options()
        ids=[]
        if encode:
            ids=[code['code_hash']]
        else:cfg.update(source_bits=64)
        if not decode:cfg.update(decoder='hard_bits')
        elif not encode:cfg.update(decoder='raw_decision',decoder_version='1.0.0')
        if wave:
            cfg['waveform']=dict(model='ofdm',parameters=dict(modulation='qam16'))
            cfg['channel']=dict(model='iq_awgn' if channel else 'iq_loopback')
        elif not channel:
            cfg['channel']=direct()
        exp=dict(code_ids=ids,config=cfg,start=False)
        preview=experiments.create(store,exp,preview=True)
        seq=experiments.create(store,dict(exp,plan_hash=preview['plan_hash']))
        [job]=store.get_sequence(seq['id'])['tasks']
        c,config,data=experiments.trace(store,dict(task_id=job['id']),bits=True)
        assert ('waveform' in config['programs'])==wave
        assert config['all_zero_codeword']==(channel and not wave)
        assert data['bits'].shape==(4,64)
        if not wave and channel:
            assert not data['bits'].any()
        elif not encode:
            assert np.array_equal(data['bits'],data['source'])
        else:
            assert np.array_equal(data['bits'],encode_message(c,data['source']))
        result=run_chunk(job['id'],c,config,0,0,17)
        assert result['bit_total']==17*(32 if encode and decode else 64)
        if not channel:assert result['errors']==result['bit_errors']==0
        if not decode:
            assert np.count_nonzero((data['llr']<0)!=data['bits'])==result['packed_bit_errors'][:4].sum()
        store.commit(job,result)
    assert len(store.codes())==1 and not store.reload()['errors']


@pytest.mark.parametrize('coded', [False,True])
@pytest.mark.parametrize('channel', [direct(flips='5, 2，1'),dict(model='awgn'),dict(model='rician',modulation='qpsk')])
def test_ber_weights_replay_and_archive(tmp_path,coded,channel):
    store=Store(tmp_path)
    cfg=options(decoder='hard_bits',timing=True,channel=channel)
    ids=[]
    if coded:
        c=store.import_codes(generate(dict(N=64,payload=24,crc=dict(width=8,polynomial='0x107'))))[0]
        ids.append(c['code_hash'])
    else:cfg['source_bits']=64
    exp=dict(config=cfg,start=False,code_ids=ids)
    seq=experiments.create(store,exp)
    [task]=store.get_sequence(seq['id'])['tasks']
    code,config,data=experiments.trace(store,dict(task_id=task['id']),bits=True)
    ref=channel['model']=='llr-input'
    if ref:
        assert config['channel']['parameters']['flips']=='1,2,5'
        assert data['source'].any()
        word=encode_message(code,append_crc(data['source'],code['crc'])) if coded else data['source']
        assert np.array_equal(data['bits'],word)
        assert np.array_equal(np.flatnonzero((data['llr'][0]<0)!=word[0]),[1,2,5])
    for i,frames in enumerate([17,12]):
        part=run_chunk(task['id'],code,config,0,i,frames,i*17)
        store.commit(task,part)
    job=store.status(task['id'],'completed')
    stats=task_statistics(job)['points'][0]['metrics']
    assert job['points'][0]['bit_total']==64*29
    assert 'decoder.time_us' not in stats and stats['channel.time_us']['value']>0
    row=next(csv.DictReader(StringIO(store.csv_bytes([job]).decode('utf-8-sig'))))
    assert row['bit_reference']=='transmitted_bits'
    if ref:
        assert row['sample_snr_db']==row['channel_modulation']==''
        assert stats['FER']['value']==1 and stats['BER']['value']==3/64
        assert stats['channel.input_ber']['value']==3/64 and stats['channel.source_weight']['value']>0
    assert not store.reload()['errors']
    assert store.audit_task(job['id'],'full')['chunks']==2
    frame_archive.archive_task(store,job['id'],'statistics')
    restored=restore(store,pack(store,capture(store,[seq['id']])[0]))['restored'][0]['tasks'][0]
    assert [c['code_hash'] for c in store.codes()]==ids
    for item in (job,restored):
        rebuilt=frame_archive.restore_task(store,item['id'])
        assert task_statistics(rebuilt)['points'][0]['metrics']==stats
        assert store.audit_task(item['id'],'full')['chunks']==2


@pytest.mark.parametrize('source',['random','zeros','ones','zero_word'])
def test_sources_and_zero_word_skip(source,monkeypatch):
    code=generate(dict(N=64,payload=32,systematic=True))
    cfg=normalize_config(options(channel=direct(source=source,strength=5.5)),[code])
    if source=='zero_word':
        def fail(_):raise AssertionError('The encoder must not run')
        monkeypatch.setattr(reference_v1.codec,'build',fail)
    trace={}
    sampler=reference_v1.build_sampler(cfg,code,0,1,17,trace=trace)
    llr=sampler(0,7)
    assert np.all(llr==5.5) and np.all((trace['llr']<0)==trace['bits'])
    if source!='random':assert (trace['source']==int(source=='ones')).all()
    full=trace['bits'].copy()
    sampler(0,4)
    assert np.array_equal(trace['bits'],full[:4])
    assert run_chunk('id',code,cfg,0,1,17,17)['bit_errors']==0
    assert cfg['all_zero_codeword']==(source=='zero_word')


def test_reference_guards_and_pairing(tmp_path):
    c=generate(dict(N=64,payload=32))
    for invalid in [dict(flips='-1'),dict(flips='00,0'),dict(flips='1,,2'),dict(flips='64'),
                    dict(flips='a'),dict(source='none'),dict(strength=0),dict(flips=False),dict(strength=float('inf'))]:
        with pytest.raises(ValueError):normalize_config(options(channel=direct(**invalid)),[c])
    for cfg in [options(channel=direct(),snrs=[0,1]), options(channel=direct(),waveform=dict(model='afdm')),
                options(channel=dict(direct(),sampler_sha256='0'*64)),
                options(channel=dict(model='iq_awgn'),decoder='hard_bits')]:
        with pytest.raises(ValueError):normalize_config(cfg,[c])
    with pytest.raises(ValueError):
        normalize_config(options(channel=direct(),max_frames=1000,batch_size=1000,chunk_size=1000,
                                 decoder='hard_bits'),[uncoded(16384)])
    direct_cfg=normalize_config(dict(channel=direct()),[c])
    assert direct_cfg['snrs']==[0.]
    with pytest.raises(ValueError):programs.check_config(dict(direct_cfg,rng='changed'))
    with pytest.raises(ValueError):programs.check_config(dict(direct_cfg,channel=dict(direct_cfg['channel'],sampler_sha256='0'*64)))
    for channel in [None,direct()]:
        a=normalize_config(options(channel=channel),[c])
        b=normalize_config(options(channel=channel,decoder='hard_bits'),[c])
        for left,right in [(a,b),(b,a)]:
            with pytest.raises(ValueError):pairing.inherit_stream(left,dict(config=right))
    store=Store(tmp_path)
    with pytest.raises(ValueError):
        experiments.create(store,dict(code_ids=['x'],config=options(source_bits=16)),preview=True)
    with pytest.raises(ValueError):
        experiments.create(store,dict(config=options(source_bits=16,decoder='scl_fast')),preview=True)


def test_direct_comparison_and_templates(tmp_path):
    store=Store(tmp_path)
    ids=[store.import_codes(generate(dict(N=64,payload=32,family=f)))[0]['code_hash'] for f in ('polar','pac')]
    cfg=options(timing=True,decoder='hard_bits',channel=direct())
    cfg.pop('adaptive')
    body=dict(axis='design',common=cfg,variants=[dict(code_id=i) for i in ids],start=False,fairness='paired')
    preview=comparisons.create(store,body,preview=True)
    assert preview['comparison']['identical_streams'] and not preview['invalid_metrics']
    assert preview['comparison']['metrics'][0]=='channel.time_us'
    seq=comparisons.create(store,dict(body,metrics=['channel.codeword_weight','BER']))
    jobs=store.get_sequence(seq['id'])['tasks']
    messages=[experiments.trace(store,dict(task_id=t['id']),bits=True)[2]['source'] for t in jobs]
    assert np.array_equal(*messages)
    item=templates.save(store,templates.from_sequence(store,dict(sequence_id=seq['id'])))
    assert templates.launch(store,item['id'],{},preview=True)['tasks_count']==2


def test_immediate_navigation_with_a_warm_list_cache(tmp_path,monkeypatch):
    from polar_sim import live_view
    monkeypatch.setattr(live_view,'monotonic',lambda:1000.)
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        assert client.get('/api/sequences').json()==[]
        for channel in (direct(),dict(model='awgn')):
            exp=dict(config=options(source_bits=32,channel=channel),start=False)
            seq=post(client,'experiments',**exp)
            live=client.get('/api/live/sequences/'+seq['id'])
            assert live.status_code==200 and live.json()['full']
            assert live.json()['tasks'][0]['config']['decoder']=='hard_bits'
        assert len(client.get('/api/live/sequences').json())==2
        assert client.get('/api/live/sequences/missing').status_code==404


def test_api_direct_bits_and_npz(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        exp=dict(config=options(source_bits=1024,channel=direct(source='ones',flips='1,4,1000')),start=False)
        data=post(client,'signals/bits',experiment=exp)
        assert data['frames']==4 and len(data['source'])==len(data['bits'])==256
        assert data['wrong']==[1,4] and data['bit_errors']==12 and data['codeword_weight']==[1024]*4
        seq=post(client,'experiments',**exp)
        job=app.state.store.get_sequence(seq['id'])['tasks'][0]
        assert post(client,'signals/bits',task_id=job['id'])==data
        visual=post(client,'programs/preview',kind='channel',task_id=job['id'])['visualization']
        assert '3 fixed flips' in visual['html_en'] and '翻转 3 位' in visual['html']
        content=client.post('/api/signals/bits.npz',json=dict(task_id=job['id'],frames=64)).content
        with np.load(BytesIO(content),allow_pickle=False) as values:
            assert values['bits'].shape==(7,1024)
            assert np.array_equal(np.flatnonzero(values['llr'][0]>0),[1,4,1000])
            assert int(values['seed'])==2**63-1
        for invalid in [{},dict(experiment=exp,task_id=job['id']),dict(experiment=exp,frames=65)]:
            assert client.post('/api/signals/bits',json=invalid).status_code==400
