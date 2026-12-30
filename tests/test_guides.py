"""Online guides must be navigable, searchable and consistent with real experiments."""
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

from fastapi.testclient import TestClient
import numpy as np
import pytest

from polar_sim import __version__
from polar_sim.web import create_app
from test_accounts import post, setup

ROOT = Path(__file__).resolve().parents[1]
PAGES = {'help':'/help', 'programs':'/api/programs/contract', 'waveforms':'/api/signals/contract',
         'api':'/api/docs', 'mcp':'/api/mcp/guide'}


class Guide(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = set()
        self.sections = []
        self.ids = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'id' in a:
            self.ids.append(a['id'])
        if tag in ('h2','h3') and 'id' in a:
            self.sections.append(a['id'])
        if tag in ('a','link','script'):
            self.links.add(a.get('href') or a['src'])


@pytest.mark.parametrize('lang,suffix',[('zh-CN',''), ('en','.en')])
def test_local_guide_assets_and_navigation(tmp_path,lang,suffix):
    app = create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        idx = f'/api/guide-index{suffix}.js'
        assert client.get(idx).status_code == 401
        setup(app,client)
        script = client.get(idx)
        assert script.status_code == 200 and 'javascript' in script.headers['content-type']
        assert script.text.startswith('const guideSections=') and script.text.rstrip().endswith(';')
        index = json.loads(script.text.split('=',1)[1].strip()[:-1])
        assert {page for page,*_ in index} == PAGES.keys()
        assert all(label and name and body for _,label,_,name,body in index)
        assert any(page == 'waveforms' and 'llr-input' in body for page,_,_,_,body in index)
        paths = set()
        for page,url in PAGES.items():
            url += '?lang='+lang
            response = client.get(url)
            assert response.is_success
            assert response.content == (ROOT/'polar_sim/static'/f'{page}{suffix}.html').read_bytes()
            assert f'<html lang="{lang}">' in response.text
            assert f'data-guide="{page}"' in response.text
            doc = Guide(response.text)
            assert len(doc.ids) == len(set(doc.ids))
            assert {'guide-find','guide-count','guide-matches'} <= set(doc.ids)
            assert {'/guide.js','/doc-theme.css',idx} <= doc.links
            assert {p+'?lang='+lang for p in PAGES.values()} <= doc.links
            assert doc.sections == [item[2] for item in index if item[0]==page]
            for link in doc.links:
                ref = urlsplit(link)
                if not ref.scheme:
                    if ref.fragment:
                        assert ref.fragment in doc.ids
                    else:
                        paths.add(urljoin(url,link))
            if page == 'help':
                assert __version__ in response.text
            assert not re.search(r'\]\([A-Z]+\.(?:en|zh-CN)\.md\)',response.text)
        for path in sorted(paths):
            assert client.get(path).status_code == 200, path


def test_first_waveform_walkthrough(tmp_path):
    app = create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        cfg = dict(source_bits=125,seed='724',batch_size=16,chunk_size=64,adaptive=False,max_frames=128,
                   waveform=dict(model='ofdm',parameters=dict(modulation='qam16',size=16,prefix=2)),
                   channel=dict(model='iq_loopback'),snrs=[0])
        exp = dict(task_type='statistics',config=cfg,start=False)
        bits = post(client,'signals/bits',experiment=exp,frames=16)
        assert bits['bit_total']==16*125 and bits['bit_errors']==0
        response = client.post('/api/signals/trace.npz',json=dict(experiment=exp,frames=16))
        assert response.status_code == 200
        with np.load(BytesIO(response.content),allow_pickle=False) as trace:
            assert trace['source'].shape==(16,125)
            assert trace['reference'].shape==(16,32)
            assert 4*trace['reference'].shape[1]-trace['source'].shape[1]==3
            assert trace['tx'].shape==(16,36) and np.array_equal(trace['tx'],trace['rx'])
            np.testing.assert_allclose(trace['reference'],trace['estimated'],rtol=0,atol=1e-12)
        cfg.update(channel=dict(model='iq_awgn'),snrs=[0,2,4])
        plan = post(client,'experiments/preview',**exp)
        assert plan['tasks_count']==3 and not plan['invalid_metrics']
        assert not app.state.store.sequences()
        seq = post(client,'experiments',**exp,plan_hash=plan['plan_hash'])
        jobs = app.state.store.get_sequence(seq['id'])['tasks']
        assert len(jobs)==3 and not app.state.store.codes()
        assert all(job['status']=='paused' and job['config']['decoder']=='hard_bits' for job in jobs)
        assert sorted(job['config']['snrs'][0] for job in jobs)==[0,2,4]
        assert post(client,'signals/trace',task_id=jobs[0]['id'])['noise_variance']>0


def test_agent_tutorial_and_typed_routes(tmp_path):
    import ast
    from test_accounts import PASSWORD
    app = create_app(tmp_path,start_engine=False)
    with TestClient(app) as client:
        setup(app,client)
        token = post(client,'tokens',name='documentation',password=PASSWORD,scopes=['run'])['token']
        client.cookies.clear()
        client.headers.pop('X-CSRF-Token')
        client.headers['Authorization']='Bearer '+token
        document = client.get('/api/openapi.json').json()
        routes = document['paths']
        assert routes['/api/local/stop']['post']['security']==[{'localControl':[]}]
        assert '202' in routes['/api/system/shutdown']['post']['responses']
        for path,handlers in routes.items():
            if not path.startswith('/api/') or 'post' not in handlers or path=='/api/local/stop':
                continue
            op = handlers['post']
            assert op['requestBody']['required']
            if 'application/zip' not in op['requestBody']['content']:
                schema = op['requestBody']['content']['application/json']['schema']
                assert any(k in schema for k in ('properties','$ref','allOf')),path
        assert routes['/api/signals/trace']['post']['x-polarsim-scope']=='run'
        assert routes['/api/experiments/preview']['post']['x-polarsim-scope']=='read'
        assert list(routes['/api/signals/bits.npz']['post']['responses']['200']['content'])==['application/octet-stream']
        for lang in ('zh-CN','en'):
            source = (ROOT/f'API.{lang}.md').read_text(encoding='utf8')
            reference = source.split('<!-- generated-routes -->')[1]
            rows = re.findall(r'^\| (GET|POST) \| `(/api/[^`]+)` \| ([^\n|]+) \|$', reference, re.M)
            expected = {(method.upper(),path) for path,ops in routes.items() if path.startswith('/api/') for method in ops}
            assert len(rows)==len(expected) and {(m,p) for m,p,_ in rows}==expected
            for method,path,grant in rows:
                scope = routes[path][method.lower()].get('x-polarsim-scope')
                if scope:
                    assert grant==scope
            # Parse only the experiment literal. Never evaluate executable snippets from a guide.
            code = re.findall(r'```python\n(.*?)\n```',source,re.S)[0]
            doc = ast.parse(code)
            exp = next(ast.literal_eval(stmt.value) for stmt in doc.body if isinstance(stmt,ast.Assign)
                       and getattr(stmt.targets[0],'id',None)=='experiment')
            plan = post(client,'experiments/preview',**exp)
            assert plan['tasks_count']==1 and not plan['invalid_metrics']
            detail = post(client,'signals/bits',experiment=exp,frames=37)
            assert detail['bit_errors']==74 and detail['bit_total']==1184 and detail['wrong']==[1,4]
            assert not app.state.store.sequences()
            for name,value in [('ExperimentPreview',plan),('BitPreview',detail),
                               ('AgentContext',client.get('/api/agent/context').json())]:
                assert set(document['components']['schemas'][name]['required'])<=value.keys()
