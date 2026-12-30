import csv
import io
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from fastapi.testclient import TestClient

from polar_sim.decoder import run_chunk
from polar_sim.model import normalize_config, point_summary
from polar_sim.pairing import compare, inherit_stream
from polar_sim.stopping import truncate_at_stop
from polar_sim.temporal_stats import consume
from polar_sim.web import create_app
from test_dev_core import auth, small_code


def test_complete_episode_first_crossing_and_legacy_rule():
    size, frames = 127, 5000
    c = dict(channel=dict(fading='doppler',episode_frames=size), stop_rule='fer_upper',
             fer_target=.98, min_frames=1, alpha=.05, relative_halfwidth=.2, adaptive=True)
    # Several checkpoints are needed even for a bound at 0.98.
    flags = np.zeros(frames, dtype=np.uint8)
    point = dict(frames=0, errors=0)
    raw = dict(packed=np.packbits(flags,bitorder='little'),frames=frames,errors=0,
               packed_bit_errors=flags,bit_errors=0,bit_total=frames*8,ber_frames=frames)
    assert truncate_at_stop(raw,point,c,frames,8) is raw
    c['episode_stopping']='complete_episode_v1'
    stopped=truncate_at_stop(raw,point,c,frames,8)
    n=stopped['frames']
    assert 0 < n < frames and n % size == 0 and stopped['bit_total']==n*8
    for k in (n-size,n):
        state=consume(None,flags[:k],0,size)
        assert point_summary(0,k,c,frames,state)['precision_met'] == (k==n)
    # A pause or a capped previous chunk may leave a partial episode.
    prefix=111
    point.update(frames=prefix,temporal=consume(None,flags[:prefix],0,size))
    after=truncate_at_stop(raw,point,c,frames+prefix,8)
    assert after['frames']+prefix==n


def test_fer_upper_and_export_and_pairing(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store
    code=store.import_codes(small_code())[0]
    def new(sequence, seed, **extra):
        cfg=dict(seed=seed,snrs=[-2],alpha=.05,min_frames=8,max_frames=160,
                 extended_max_frames=160,chunk_size=32,batch_size=8,auto_extend=False)
        cfg.update(extra.pop('config',{}))
        return store.create_batch(sequence,[code['code_hash']],[4],cfg,start=False,**extra)[0]
    a,b=[store.create_sequence(n)['id'] for n in ('A','B')]
    c1=new(a,49,config=dict(stop_rule='fer_upper',fer_target=.2))
    c2=new(b,52,baseline_task_id=c1['id'])
    assert c2['config']['seed']=='49'
    for task,counts in ((c1,[32,19]),(c2,[32,32,20])):
        for i,count in enumerate(counts):
            store.commit(task,run_chunk(task['id'],code,task['config'],0,i,count))
    t1,t2=(store.get_task(t['id']) for t in (c1,c2))
    paired=compare(store,t1,t2)
    assert (paired['frames'],paired['only_a'],paired['only_b'])==(51,0,0)
    assert paired['both']==t1['total_errors']
    row=next(csv.DictReader(io.StringIO(store.csv_bytes([t1]).decode('utf-8-sig'))))
    assert row['fer_target']=='0.2' and row['stop_rule']=='fer_upper' and row['frame_end_exclusive']=='51'
    assert point_summary(0,160,c1['config'],160)['stop_reason']=='fer_upper_target'
    assert not compare(store,t1,dict(t2,config=dict(t2['config'],rng_snr_index=2)))['compatible']
    with pytest.raises(ValueError):inherit_stream(dict(t2['config'],snrs=[0]),t1)
    with pytest.raises(ValueError):normalize_config(dict(c1['config'],fer_target=float('nan')),[code])


def test_live_delta_and_health_during_store_io(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store
    with TestClient(app) as client:
        auth(client,app)
        import time
        code=store.import_codes(small_code())[0]
        sid=store.create_sequence('测试')['id']
        task=store.create_batch(sid,[code['code_hash']],[4],dict(snrs=[1]),start=False)[0]
        live=client.get('/api/sequences').json()
        assert live[0]['tasks_count']==1
        first=client.get('/api/live/sequences/'+sid).json()
        assert first['full'] and first['tasks'][0]['points'][0]['frames']==0
        with ThreadPoolExecutor(max_workers=1) as pool:
            with store.lock:
                assert pool.submit(client.get,'/api/health').result(timeout=3).status_code==200
        store.commit(task,run_chunk(task['id'],code,task['config'],0,0,5))
        time.sleep(.36)
        delta=client.get('/api/live/sequences/'+sid,params={'since':first['revision']}).json()
        assert not delta['full'] and delta['tasks'][0]['points'][0]['frames']==5
        assert not client.get('/api/live/sequences/'+sid,params={'since':delta['revision']}).json()['tasks']
