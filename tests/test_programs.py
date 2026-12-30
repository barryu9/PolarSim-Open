"""Exercise program adapters using both frozen native kernels and actual external modules."""
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
import io
import json
from pathlib import Path
import shutil
import numpy as np
import pytest

from polar_sim.decoder import run_chunk
from polar_sim.file_store import Store
from polar_sim.generator import generate
from polar_sim.matrix_code import encode_message
from polar_sim.model import normalize_code, normalize_config, digest
from polar_sim.programs import catalog, resolve
from polar_sim.program_import import install
from polar_sim.web import create_app
from fastapi.testclient import TestClient
from test_dev_core import auth

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture
def plugins(tmp_path,monkeypatch):
    path=tmp_path/'programs'
    monkeypatch.setenv('POLARSIM_PROGRAM_DIR',str(path))
    for spec in (ROOT/'examples/programs').glob('*/*/*/manifest.json'):
        assert install(spec.parent,verify_in_process=True)['passed']
    return path


def repetition():
    return generate(dict(design='repeat_demo',design_version='1.0.0',parameters={'length':7}))


def options():
    return dict(snrs=[0],list_size=1,decoder='sum_demo',decoder_version='1.0.0',
                channel=dict(model='bsc_demo',version='1.0.0',parameters=dict(p=.24)),
                decoder_parameters={'clip':5.0},chunk_size=256,batch_size=67,seed='9223372036854775807')


def test_example_roundtrip(plugins,tmp_path):
    items,errors=catalog()
    assert not errors and len(items)==27
    assert {p['version'] for p in items if not p['builtin']}=={'1.0.0','1.1.0'}
    assert all(p['compatibility']['performance']['relative']>0 for p in items if not p['builtin'])
    for program in items:
        assert set(program['readme'])=={'en','zh-CN'}
    code=repetition()
    assert code['family']=='x_repeat'
    assert encode_message(code,[[0],[1]]).tolist()==[[0]*7,[1]*7]
    store=Store(tmp_path/'data')
    store.import_codes(code)
    sequence=store.create_sequence('Compare plugin options')
    [a]=store.create_batch(sequence['id'],[code['code_hash']],[1],options(),start=False)
    alt=dict(options(),decoder_parameters={'clip':2})
    [b]=store.create_batch(sequence['id'],[code['code_hash']],[1],alt,start=False)
    assert a['decoder_id']!=b['decoder_id']
    assert a['document']['kernel_sha256']==a['config']['programs']['decoder']['sha256']
    with ProcessPoolExecutor(max_workers=1) as pool:
        r=pool.submit(run_chunk,a['id'],code,a['config'],0,0,256,0).result(timeout=35)
    direct=run_chunk(a['id'],code,a['config'],0,0,256,0)
    assert r['errors']==r['bit_errors']>0
    assert np.array_equal(r['packed'],direct['packed'])
    store.commit(a,r)
    assert store.audit_task(a['id'])['chunks']==1
    restored=Store(store.root)
    assert not restored.file_errors
    assert restored.get_task(a['id'])['points'][0]['frames']==256
    source=plugins/'decoder/sum_demo/1.0.0/program.py'
    source.write_text(source.read_text()+'\n# changed\n')
    with pytest.raises(ValueError,match='指纹'):
        run_chunk(a['id'],code,a['config'],0,1,256)
    assert Store(store.root).get_task(a['id'])['points'][0]['frames']==256
    with pytest.raises(ValueError,match='指纹|变化'):
        store.create_batch(sequence['id'],[code['code_hash']],[1],dict(alt,snrs=[3]),start=False)


def test_version_discovery_requires_exact_identity(plugins):
    path=plugins/'channel/bsc_demo'
    other=path/'1.2.0'
    shutil.copytree(ROOT/'examples/programs/channel/bsc_demo/1.0.0',other)
    assert catalog()[1]
    meta=other/'manifest.json'
    meta.write_text(json.dumps(dict(json.loads(meta.read_text('utf8')),version='1.2.0')),encoding='utf8')
    assert catalog()[1]
    draft=plugins.parent/'proposed'
    other.rename(draft)
    install(draft,verify_in_process=True)
    assert not catalog()[1]
    assert resolve('channel','bsc_demo','1.0.0')['sha256']!=resolve('channel','bsc_demo','1.2.0')['sha256']
    with pytest.raises(ValueError):resolve('channel','../bsc_demo','1.0.0')
    with pytest.raises(ValueError):resolve('decoder','scl_fast','9.9.9')
    with pytest.raises(ValueError):resolve('design','repeat_demo')
    with pytest.raises(ValueError):generate(dict(design='repeat_demo',design_version='1.0.0',parameters={'length':False}))


@pytest.mark.parametrize('mutate',[
    {'decoder_parameters':{'clip':-1}},{'decoder_parameters':{'unknown':3}},
    {'list_size':3},{'decoder_version':'0.0.1'},
    {'channel':{'model':'bsc_demo','version':'1.0.0','parameters':{'p':float('nan')}}},
    {'channel':{'model':'awgn','modulation':'qpsk'}}])
def test_incompatible_external_parameters(plugins,mutate):
    with pytest.raises(ValueError):
        normalize_config(dict(options(),**mutate),[repetition()])


@pytest.mark.parametrize('program,source',[
    ('channel/bsc_demo','def channel(context,parameters): return [[0.0]]'),
    ('decoder/sum_demo','def build_decoder(*args): return lambda x: ([True]*len(x),[0]*len(x))')])
def test_runtime_shape_checks(plugins,program,source):
    (plugins/program/'1.0.0/program.py').write_text(source,encoding='utf8')
    draft=plugins.parent/'bad-program'
    (plugins/program/'1.0.0').rename(draft)
    with pytest.raises(ValueError,match='信道|译码'):
        install(draft,verify_in_process=True)
    assert not (plugins/program/'1.0.0').exists()


@pytest.mark.parametrize('value',[
    {'N':4,'checks':[[0,0,1],[2,3]]},
    {'N':4,'checks':[[0,1],[0,1],[2,3]]},
    {'N':4,'checks':[[0,1],[0,2]]},
    {'N':4,'checks':[[0,1],[2,3]],'K':3},
    {'N':4,'checks':[[0,1],[2,3]],'profile':[0,1]}])
def test_matrix_rejections(value):
    with pytest.raises(ValueError):normalize_code(dict(family='ldpc',**value))


def test_ldpc_encoder_decoder_and_polar_family_gate(tmp_path):
    from polar_sim.linear_codes import MinSum
    c=generate(dict(design='ldpc_ira',parameters=dict(length=72,dimension=36,degree=3,seed=15)))
    assert normalize_code(c)==c and c['rank']==36
    messages=np.random.default_rng(42).integers(0,2,size=(50,36))
    words=encode_message(c,messages)
    np.testing.assert_array_equal(words[:,:36],messages)
    for row in c['checks']:assert not (words[:,row].sum(axis=1)%2).any()
    solver=MinSum(c,dict(iterations=10,scale=.8))
    flags,bits=solver.statistics(10.*(1.-2.*words))
    np.testing.assert_array_equal(bits,messages.sum(axis=1))
    np.testing.assert_array_equal(flags,messages.any(axis=1))
    with pytest.raises(ValueError,match='码族'):
        normalize_config(dict(decoder='scl_fast'),[c])
    with pytest.raises(ValueError,match='码族'):
        normalize_config(dict(decoder='ldpc_minsum'),[generate(dict(N=16,payload=8))])
    cfg=normalize_config(dict(decoder='ldpc_minsum',snrs=[1],batch_size=15),[c])
    a=run_chunk('ldpc',c,cfg,0,0,128)
    b=run_chunk('ldpc',c,dict(cfg,batch_size=1),0,0,128)
    np.testing.assert_array_equal(a['packed_bit_errors'],b['packed_bit_errors'])
    assert a['errors']>0 and 'scl_records' not in a


def test_legacy_snapshot_and_admission_policy(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        auth(client,app)
        p=next(t for t in client.get('/api/programs').json()['items'] if t['id']=='awgn')
        store=app.state.store
        c=store.import_codes(generate(dict(N=32,payload=16)))[0]
        s=store.create_sequence('Protected')
        [t]=store.create_batch(s['id'],[c['code_hash']],[2],dict(snrs=[0]),start=False)
        assert client.post('/api/programs/availability',json=dict(p,enabled=False)).is_success
        with pytest.raises(ValueError,match='停用'):
            store.create_batch(s['id'],[c['code_hash']],[2],dict(snrs=[1]),start=False)
        config=deepcopy(t['config'])
        config.pop('programs')
        original=run_chunk(t['id'],c,config,0,0,50)
        after=run_chunk(t['id'],c,t['config'],0,0,50)
        np.testing.assert_array_equal(original['packed_bit_errors'],after['packed_bit_errors'])
        store.commit(t,after)
        assert store.audit_task(t['id'])['chunks']==1


def test_distinct_plot_sources_and_export(plugins,tmp_path):
    app=create_app(tmp_path/'data',start_engine=False)
    with TestClient(app) as client:
        auth(client,app)
        store=app.state.store
        c=store.import_codes(repetition())[0]
        s=store.create_sequence('Comparison')
        for x in [2,3]:
            store.create_batch(s['id'],[c['code_hash']],[1],dict(options(),decoder_parameters={'clip':x}),start=False)
        curves=client.get('/api/plot-curves?sequences='+s['id']).json()
        assert len({v['id'] for v in curves})==2
        assert len({v['label'] for v in curves})==2
        payload=store.csv_bytes(store.tasks()).decode('utf-8-sig')
        assert 'decoder_parameters' in payload
        assert client.get('/api/programs/contract?lang=en').status_code==200


def package(folder):
    import zipfile
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for file in folder.iterdir():
            if file.is_file():
                z.write(file,file.name)
    return out.getvalue()


def test_web_stages_without_execution_and_local_cli_publishes(tmp_path,monkeypatch):
    root=tmp_path/'programs'
    monkeypatch.setenv('POLARSIM_PROGRAM_DIR',str(root))
    app=create_app(tmp_path/'data',start_engine=False)
    with TestClient(app) as client:
        auth(client,app)
        resp=client.post('/api/programs/import',content=package(ROOT/'examples/programs/design/repeat_demo/1.0.0'))
        assert resp.status_code==200,resp.text
        assert resp.json()['status']=='awaiting_local_test'
        assert len(catalog()[0])==19 and not root.exists()
        source=app.state.store.root/resp.json()['file']
        report=install(source)
        assert report['passed'] and 'visualization' in report['checks']
        assert len(catalog()[0])==20
        with pytest.raises(ValueError,match='已存在'):install(source)
        assert repetition()['metadata']['visualization']['type']=='groups'
        assert client.post('/api/programs/import',content=b'not a valid package').status_code==400


@pytest.mark.parametrize('html',['<script>1</script>','<a href="example">x</a>','<div onclick="fake">x</div>',
                                '<iframe></iframe>','<svg><foreignObject></foreignObject></svg>','<div>unclosed'])
def test_invalid_visual_is_rejected(html):
    from polar_sim.programs import visualization
    with pytest.raises(ValueError):
        visualization(html,32)


def test_sandboxed_visual_is_single_use(tmp_path):
    from polar_sim.programs import visualization
    html='<style>strong{color:navy}</style><strong>Example</strong><svg viewBox="0 0 30 4"><rect width="5" height="1"/></svg>'
    assert visualization(html,16)==dict(type='html',html=html)
    app=create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        auth(client,app)
        path=client.post('/api/programs/visual',json={'html':html}).json()['src']
        r=client.get(path)
        assert r.status_code==200 and html in r.text
        assert 'sandbox' in r.headers['content-security-policy'] and "script-src 'none'" in r.headers['content-security-policy']
        assert r.headers['x-frame-options']=='SAMEORIGIN' and client.get(path).status_code==404


def test_tampered_receipts_in_zip_are_rejected(tmp_path):
    import zipfile
    from polar_sim.program_import import package_files
    for name in ('compatibility.json','../program.py','app/other.py'):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr(name,b'{}')
        with pytest.raises(ValueError):
            package_files(buf.getvalue())
