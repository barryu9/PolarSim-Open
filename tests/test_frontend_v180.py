"""Workbench assets and examples exercised against the real, isolated API."""
from html.parser import HTMLParser
import json
from pathlib import Path
import re

from fastapi.testclient import TestClient
import pytest

from polar_sim import __version__
from polar_sim.web import create_app

ROOT = Path(__file__).resolve().parents[1]


class Workbench(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self.sheets = []
        self.ids = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script':
            self.scripts.append(attrs['src'])
        if tag == 'link' and attrs.get('rel') == 'stylesheet':
            self.sheets.append(attrs['href'])
        if 'id' in attrs:
            self.ids.append(attrs['id'])


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path, start_engine=False)
    with TestClient(app) as session:
        yield session


@pytest.fixture
def api(client):
    auth = client.app.state.auth
    auth.setup(auth.bootstrap, 'local-test-password')
    token = client.post('/api/auth/login', json={'password': 'local-test-password'}).json()['csrf']
    client.headers['x-csrf-token'] = token
    return client


def test_workbench_deep_link_and_bundled_assets(client):
    response = client.get('/generator')
    assert response.status_code == 200
    assert response.content == client.get('/').content
    page = Workbench()
    page.feed(response.text)
    assert len(page.ids) == len(set(page.ids))
    assert {'auth-language', 'language-select', 'generator-form', 'code-form',
            'tasks-tab', 'charts-tab', 'ui-tip'} <= set(page.ids)
    assert page.scripts[0] == '/locale.js'
    assert page.scripts[-1] == '/interface.js'
    assert {'/design.js', '/monitor.js'} <= set(page.scripts)
    assert {'/monitor.css', '/design.css'} <= set(page.sheets)
    for url in page.scripts + page.sheets:
        assert url.startswith('/') and not url.startswith('//')
        asset = client.get(url)
        assert asset.status_code == 200
        assert asset.content == (ROOT/'polar_sim/static'/url[1:]).read_bytes()
    assert client.get('/api/docs?lang=en').status_code == 401
    assert client.get('/web.py').status_code == 404


@pytest.mark.parametrize('page,filename', [('/help', 'help'), ('/api/docs', 'api')])
def test_document_locales_and_fallback(api, page, filename):
    for query, locale, suffix in [('', 'zh-CN', ''), ('?lang=en', 'en', '.en'),
                                  ('?lang=unknown', 'zh-CN', '')]:
        data = api.get(page + query)
        assert data.status_code == 200
        assert f'<html lang="{locale}">' in data.text
        assert data.content == (ROOT/'polar_sim/static'/f'{filename}{suffix}.html').read_bytes()


def test_generated_openapi_matches_running_app(api):
    doc = api.get('/api/openapi.json').json()
    assert doc['info']['version'] == __version__
    assert doc == json.loads((ROOT/'polar_sim/static/openapi.json').read_text(encoding='utf8'))


def test_quick_reference_examples_and_metadata(api):
    reference = (ROOT/'API.en.md').read_text(encoding='utf8')
    request, batch = [json.loads(s) for s in re.findall(r'```json\n(.*?)\n```', reference, re.S)]
    code = api.post('/api/codes/generate', json=request).json()
    assert code['K'] == 32 and code['payload'] == 24
    assert api.get('/api/codes').json() == []
    code['metadata']['construction']['valid_for_code_hash'] = code['code_hash']
    saved = api.post('/api/codes/save', json={'code': code}).json()
    assert saved['code_hash'] == code['code_hash']
    assert saved['metadata'] == code['metadata']
    assert api.post('/api/codes/save', json={'code': code}).status_code == 400
    sequence = api.post('/api/sequences', json={'name': 'Trial'}).json()
    endpoint = '/api/sequences/' + sequence['id'] + '/tasks/'
    batch['code_ids'] = [saved['code_hash']]
    assert api.post(endpoint+'preview', json=batch).status_code == 200
    assert not api.get('/api/sequences/' + sequence['id']).json()['tasks']
    tasks = api.post(endpoint+'batch', json=batch).json()
    assert len(tasks) == 4
    assert all(t['status'] == 'paused' and t['config']['seed'] == '9223372036854775807' for t in tasks)
