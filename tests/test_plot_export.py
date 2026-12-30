"""Scientific snapshot exports preserve zeros, missing counts, Unicode and exact seeds."""
import ast
import csv
from copy import deepcopy
import io
import zipfile
import pytest
from fastapi.testclient import TestClient
from polar_sim.plot_export import export_code, snapshot, mtext
from polar_sim.web import create_app


def fixture():
    return dict(title="中文曲线 'quoted'",axes=dict(xmin=-.2,xmax=2.2,ymin=.001,ymax=1,yscale='log',xticks=[0,1,2],yticks=[.001,.01,.1,1]),curves=[
        dict(id='code:2',label="Curve 'quoted'; % safely data\n中文",color='#078375',N=16,K=8,payload=8,list_size=2,decoder='scl_fast',sequence_name='测试序列',points=[
            dict(snr=0,fer=0,ci=[0,.08],frames=100,errors=0,seed='9223372036854775807',task_id='task_1',status='frame_cap_unconverged'),
            dict(snr=1,fer=.1,ci=[.02,.3],frames=100,errors=10,seed='9223372036854775807'),
            dict(snr=2,fer=.03,ci=[.03,.03],ci_known=False,frames=None,errors=None)])])


@pytest.mark.parametrize('language',['python','matlab'])
@pytest.mark.parametrize('mode',['embedded','csv'])
def test_both_languages_both_data_modes(language,mode):
    content,media,ext=export_code(dict(language=language,data_mode=mode,snapshot=fixture()))
    if mode=='csv':
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            assert z.testzip() is None
            code=z.read('plot.py' if language=='python' else 'polarsim_plot.m').decode('utf-8')
            rows=list(csv.DictReader(io.StringIO(z.read('plot_data.csv').decode('utf-8-sig'))))
            assert len(rows)==3 and rows[0]['FER']=='0.0' and rows[0]['plot_y']=='0.08' and rows[0]['upper_bound']=='1'
            assert rows[0]['seed']=='9223372036854775807'
            assert rows[2]['frames']==rows[2]['errors']=='' and rows[2]['ci_known']=='0'
            assert rows[0]['label']==fixture()['curves'][0]['label']
    else:code=content.decode('utf-8')
    if language=='python':ast.parse(code)
    else:
        assert 'Interpreter' in code and 'eval(' not in code
        if mode=='csv':assert "'seed'" in code and "'string'" in code and 'readtable(csv_path,opts)' in code
        else:assert "'9223372036854775807'" in code and 'char([' in code


def test_snapshot_does_not_mutate_source_and_retains_actual_zero():
    source=fixture();copy=deepcopy(source);result=snapshot(source)
    assert source==copy
    assert result['curves'][0]['points'][0]['fer']==0 and result['curves'][0]['points'][0]['plot_y']==.08
    assert result['curves'][0]['points'][2]['errors'] is None
    source['curves'][0]['list_size']='256'
    assert snapshot(source)['curves'][0]['list_size']==256
    assert mtext("';disp('oops');%") == "''';disp(''oops'');%'"


@pytest.mark.parametrize('case',['nan','axis','color','empty','unstarted','negative','zero_log'])
def test_invalid_export_rejected(case):
    source=fixture();p=source['curves'][0]['points'][0]
    if case=='nan':p['fer']=float('nan')
    elif case=='axis':source['axes']['ymin']=0
    elif case=='color':source['curves'][0]['color']="red');exec"
    elif case=='empty':source['curves']=[]
    elif case=='unstarted':p['frames']=0
    elif case=='negative':p['errors']=-1
    elif case=='zero_log':p.update(frames=None,errors=None,ci=[0,0])
    with pytest.raises(ValueError):snapshot(source)


def test_authenticated_api_export_and_csv_unknown_counts(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    app.state.auth.setup(app.state.auth.bootstrap,'plot-export-test-password')
    with TestClient(app) as c:
        assert c.post('/api/plots/export-code',json={}).status_code==401
        r=c.post('/api/auth/login',json={'password':'plot-export-test-password'});c.headers['x-csrf-token']=r.json()['csrf']
        r=c.post('/api/plots/export-code',json=dict(language='python',data_mode='csv',snapshot=fixture()))
        assert r.is_success and "filename*=UTF-8''" in r.headers['content-disposition']
        assert c.get('/plotting.js').status_code==200
        curve=c.post('/api/plots/import-csv',json={'name':'external','csv':'EbN0_dB,FER\n1,0.125\n'}).json()[0]
        assert curve['points'][0]['frames'] is None and curve['points'][0]['errors'] is None
        assert curve['points'][0]['ci_known'] is False and curve['points'][0]['fer']==.125
        curve=c.post('/api/plots/import-csv',json={'csv':'EbN0_dB,FER,N,K,payload,L\n1,0.125,16,8,8,256\n'}).json()[0]
        assert curve['N']==16 and curve['K']==8 and curve['payload']==8
        r=c.post('/api/plots/export-code',json=dict(language='matlab',data_mode='embedded',snapshot=fixture()))
        assert r.is_success and 'polarsim_plot_matlab_' in r.headers['content-disposition']
