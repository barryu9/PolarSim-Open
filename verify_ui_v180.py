"""Exercise the bilingual v1.8.0 workbench in Chrome against an isolated running server."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx

from polar_sim import __version__
from polar_sim.decoder import run_chunk
from polar_sim.file_store import Store
from polar_sim.generator import generate

ROOT = Path(__file__).resolve().parent
PASSWORD = 'Local-Web-Preview-2026'


def fixture(folder):
    store = Store(folder)
    constructions = [
        ('5G Polar · N64 K32', '基准码与列表大小比较', '5G 母码 · AWGN 基准', 'polar', '5g'),
        ('PAC · N64 K32', '卷积预编码与极化子码对比', 'PAC 码列表译码', 'pac', 'rm_pw'),
        ('RM-GA · N64 K32', '构造方法与设计信噪比比较', 'RM-GA 构造比较', 'polar', 'rm_ga'),
    ]
    sequences = []
    for index, (label, description, name, family, method) in enumerate(constructions):
        code = generate(dict(N=64, payload=32, family=family, method=method, name=label))
        store.import_codes(code)
        sequence = store.create_sequence(name, description)
        sequences.append(sequence['id'])
        tasks = store.create_batch(sequence['id'], [code['code_hash']], [4], dict(
            snrs=[1.5, 2, 2.5], seed=6721+index, adaptive=False, max_frames=10_000_000,
            chunk_size=64, batch_size=8,
        ), start=False)
        for task in tasks:
            for i in range(index+2):
                result = run_chunk(task['id'], code, task['config'], 0, i, 64)
                store.commit(task, result)
    # Input extremes are intentional. Use distinct code identities and avoid
    # production directories, credentials or snapshots in the fixture.
    code = generate(dict(N=128, payload=52, family='ebch', method='ga', ebch_distance=10,
                         name='LongName_'+'X'*151, description='UnbrokenText'*330))
    store.import_codes(code)
    code = generate(dict(N=64, payload=31, family='polar', method='bec', erasure_probability=.36,
                         name='BEC · N64 K31', description='Erasure probability 0.36'))
    store.import_codes(code)
    code = generate(dict(N=64, payload=24, family='polar', method='pw',
                         crc=dict(width=8, polynomial='0x107'), name='PW · CRC-8'))
    store.import_codes(code)
    for payload in range(3, 28):
        store.import_codes(generate(dict(N=128, payload=payload, method='pw', name=f'ZZ trial {payload:02d}')))
    store.create_sequence('Sequence_'+'Y'*151, 'LongDescription'*250)
    sweep = store.create_sequence('List sweep', 'Cross-page selection and CSV')
    store.create_batch(sweep['id'], [code['code_hash']], [4, 8], dict(
        snrs=[round(1 + i / 20, 2) for i in range(72)], seed='9223372036854775807',
        adaptive=False, max_frames=128, chunk_size=64, batch_size=8), start=False)
    return sequences


def verify(scratch, source, tag='v180'):
    data = scratch/'data'
    sequences = fixture(data)
    executable = ROOT.parent/'app/PolarSim.exe'
    if not executable.is_file():
        executable = ROOT/f'release/PolarSim-v{__version__}-Portable-Windows-x64/app/PolarSim.exe'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]

    launch = [sys.executable, ROOT/'launcher.py'] if source else [executable]
    with (scratch/'server.log').open('wb') as log, httpx.Client(base_url=f'http://127.0.0.1:{port}', timeout=20) as client:
        env=dict(os.environ,POLARSIM_PROGRAM_DIR=str(scratch/'programs'))
        server = subprocess.Popen([*launch, '--data', data, '--port', str(port)], stdout=log, stderr=log,env=env)
        try:
            for _ in range(180):
                if server.poll() is not None:
                    raise RuntimeError('Isolated server exited on startup')
                try:
                    if client.get('/api/health').is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.15)
            else:
                raise TimeoutError('Isolated server did not start')
            token = json.loads((data/'first_login.json').read_text('utf8'))['setup_token']
            client.post('/api/auth/setup', json=dict(token=token, password=PASSWORD)).raise_for_status()
            auth = client.post('/api/auth/login', json=dict(password=PASSWORD))
            auth.raise_for_status()
            client.headers['X-CSRF-Token'] = auth.json()['csrf']
            client.post('/api/resources', json=dict(mode='thread', workers=2, core_count=2, max_active_sequences=2)).raise_for_status()
            sample=ROOT/'examples/programs/channel/bsc_demo/1.0.0'
            probe=subprocess.run([*launch,'--data',data,'--program-import',sample],capture_output=True,
                    env=dict(env,POLARSIM_IMPORT_PASSWORD=PASSWORD,POLARSIM_IMPORT_EMAIL=''),timeout=90)
            assert probe.returncode==0,probe.stdout.decode('utf-8','replace')[-600:]
            script = [ 'node', ROOT/'verify_ui_v180.cjs', str(port), scratch/'profile',
                       sequences[0], PASSWORD, str(scratch), tag, '' if source else executable.parent.parent/'docs' ]
            result = subprocess.run(script, capture_output=True, timeout=320)
            for image in scratch.glob('*.png'):
                (ROOT/f'{tag}_{image.name}').write_bytes(image.read_bytes())
            if result.returncode:
                raise AssertionError(result.stderr.decode('utf8', errors='replace'))
            report = json.loads(result.stdout)
            report.update(version=__version__, run='source' if source else 'frozen', passed=True)
            if not source:
                report['executable_sha256'] = sha256(executable.read_bytes()).hexdigest()
                ui = executable.parent/'_internal/polar_sim/static'
                report['ui_assets_sha256'] = {
                    p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(ui.iterdir())
                    if p.suffix in {'.html', '.css', '.js', '.svg'}
                }
            return report
        finally:
            if server.poll() is None:
                try:
                    local = json.loads((data/'local_control.json').read_text('utf8'))
                    client.post('/api/local/stop', headers={'X-Local-Token': local['token']}).raise_for_status()
                    server.wait(timeout=25)
                finally:
                    if server.poll() is None:
                        server.kill()
                        server.wait(timeout=10)


def main(tag='v180'):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', action='store_true')
    args = parser.parse_args()
    temporary = TemporaryDirectory(dir=ROOT, prefix=f'.{tag}-ui-')
    temp = temporary.name
    try:
        report = verify(Path(temp), args.source, tag)
    finally:
        # Windows can briefly retain memory-mapped browser dictionaries after exit.
        for attempt in range(24):
            try:
                temporary.cleanup()
                break
            except (PermissionError, NotADirectoryError):
                if attempt == 23:
                    raise
                time.sleep(.5)
    report['temporary_fixtures_removed'] = not Path(temp).exists()
    filename = f'{tag}_source_ui_verification.json' if args.source else f'{tag}_ui_verification.json'
    (ROOT/filename).write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', 'utf8')
    print(json.dumps(report, ensure_ascii=True))


if __name__ == '__main__':
    main()
