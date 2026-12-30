"""Install v1.6.0, upgrade the same portable directory, and replay both sides of the boundary."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import io
import json
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
import uuid
import zipfile

import httpx
import numpy as np

from polar_sim import __version__
from polar_sim.decoder import run_chunk
from polar_sim.scl_diagnostics import COUNTERS
from polar_sim.store import Store
from verify_upgrade_v160 import ROOT, POWERSHELL, api, bundle, digest, export_records, hashes, wait_for


def verify(directory, wait_seconds):
    old, new = '1.6.0', '1.7.0'
    assert __version__ == new
    install = directory/bundle(old).name
    with zipfile.ZipFile(str(bundle(old))+'.zip') as archive:
        archive.extractall(directory)
    archive = Path(str(bundle(new))+'.zip')
    checksum = Path(str(archive)+'.sha256')
    data = install/'data'
    password = 'ui-upgrade-' + uuid.uuid4().hex
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    url = f'http://127.0.0.1:{port}'

    def script(name, *args):
        command = [str(POWERSHELL), '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                   str(install/name), *map(str, args)]
        ran = subprocess.run(command, capture_output=True, timeout=240)
        if ran.returncode:
            raise RuntimeError((ran.stdout+ran.stderr).decode(errors='replace')[-2000:])

    @contextmanager
    def login():
        with httpx.Client(base_url=url, timeout=45) as client:
            client.headers['X-CSRF-Token'] = api(client, '/api/auth/login', {'password':password})['csrf']
            yield client

    def complete(client, task, frames):
        return wait_for(lambda: api(client,'/api/tasks/'+task),
                        lambda t:t['status']=='completed' and t['total_frames']==frames)

    try:
        script('Install.ps1', '-NoStart', '-Port', port)
        script('SafeStart.ps1', '-NoBrowser')
        with httpx.Client(base_url=url) as client:
            assert api(client, '/api/health')['version'] == old
            token = json.loads((data/'first_login.json').read_text('utf-8'))['setup_token']
            api(client,'/api/auth/setup',{'token':token, 'password':password})
        with login() as client:
            api(client,'/api/resources',dict(mode='process',workers=1,core_count=1,max_active_sequences=1))
            sequence = api(client,'/api/sequences',{'name':'UI upgrade sample'})['id']
            code = api(client,'/api/codes/generate',dict(N=32,payload=16,family='polar',method='5g',save=True))
            [task] = api(client, '/api/sequences/'+sequence+'/tasks/batch', dict(code_ids=[code['code_hash']],
                list_sizes=[4],config=dict(snrs=[-2],seed='71',adaptive=False,max_frames=32,
                chunk_size=8,batch_size=4),start=True))
            task_id = task['id']
            oldtask = complete(client,task_id,32)
            previous = export_records(client,task_id)
            assert len(previous)==4
        script('SafeStop.ps1','-NoPause')
        original = hashes(data)
        psg = {p:p.read_bytes() for p in data.rglob('*.psg')}
        assert psg
        print('v1.6.0 fixture stopped with 32 committed frames.', flush=True)
        deadline = time.monotonic()+wait_seconds
        def current_archive_ready():
            if not checksum.is_file() or not archive.is_file():
                return False
            with zipfile.ZipFile(archive) as package:
                manifest = json.loads(package.read(bundle(new).name+'/PACKAGE_SHA256.json'))
            static = ROOT/'polar_sim/static'
            return all(manifest.get('app/_internal/polar_sim/static/'+file.name)==digest(file)
                       for file in static.iterdir() if file.is_file())
        while not current_archive_ready() and time.monotonic()<deadline:
            time.sleep(1)
        assert current_archive_ready(), 'ZIP does not yet contain the current web assets'
        assert checksum.is_file() and digest(archive)==checksum.read_text('ascii').split()[0]
        script('Install.ps1','-UpgradeZip',archive,'-NoStart')
        assert hashes(data) == original, 'Upgrade changed a data file'
        executable = digest(install/'app/PolarSim.exe')
        assert executable == digest(bundle(new)/'app/PolarSim.exe')
        assert json.loads((install/'VERSION.json').read_text('utf-8'))['version'] == new
        script('SafeStart.ps1','-NoBrowser')
        assets = {'/':'index.html','/theme.css':'theme.css','/overview.css':'overview.css',
                  '/overview.js':'overview.js','/shell.js':'shell.js','/workpages.css':'workpages.css',
                  '/workpages.js':'workpages.js','/polarsim.svg':'polarsim.svg','/help':'help.html',
                  '/api/docs':'api.html','/doc-theme.css':'doc-theme.css'}
        with login() as client:
            assert api(client,'/api/health')['version'] == new
            for route,name in assets.items():
                response = client.get(route)
                response.raise_for_status()
                assert sha256(response.content).hexdigest()==digest(ROOT/'polar_sim/static'/name), name
            assert export_records(client,task_id) == previous
            point = api(client,'/api/tasks/'+task_id)['points'][0]
            assert all(point[k]==oldtask['points'][0][k] for k in ('frames','errors','FER','BER','bit_errors'))
            api(client, '/api/tasks/'+task_id+'/budget', {'budget':{'max_frames':96}})
            after = complete(client,task_id,96)
            assert export_records(client,task_id)[:4] == previous
        script('SafeStop.ps1','-NoPause')
        assert all(path.read_bytes().startswith(old_bytes) for path,old_bytes in psg.items())
        store = Store(data)
        assert store.audit_task(task_id,'full')['chunks'] == 12
        total_errors = bit_errors = 0
        for i in range(12):
            record = store.chunk_record(task_id,i)
            sample = run_chunk(task_id, code, after['config'], 0, i, 8, i*8)
            with np.load(io.BytesIO(record.archive_bytes()),allow_pickle=False) as arrays:
                np.testing.assert_array_equal(arrays['packed_errors'],sample['packed'])
                np.testing.assert_array_equal(arrays['bit_errors'],sample['packed_bit_errors'])
                assert arrays['scl_errors'].tobytes() == sample['scl_records'].tobytes()
            meta = record.metadata()
            assert all(meta[k] == sample[k] for k in COUNTERS)
            total_errors += sample['errors']
            bit_errors += sample['bit_errors']
        assert after['points'][0]['FER']==total_errors/96
        assert after['points'][0]['BER']==bit_errors/(96*code['payload'])
        return dict(version=new,passed=True,executable_sha256=executable,upgraded_from=old,
                    installer='v1.6.0 Install.ps1 -UpgradeZip',data_files_sha256_unchanged=len(original),
                    original_chunk_archive_hashes_unchanged=len(previous),original_segment_prefixes_unchanged=len(psg),
                    old_credentials_accepted=True,http_response_assets_verified=assets,initial_frames=32,
                    final_frames=96,full_audit_chunks=12,replayed_fer_ber_scl_frames=96,
                    frame_errors=total_errors,bit_errors=bit_errors)
    finally:
        if (data/'local_control.json').is_file():
            script('SafeStop.ps1','-NoPause')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait-build',type=int,default=0)
    args=parser.parse_args()
    with TemporaryDirectory(dir=ROOT,prefix='.v170-upgrade-') as tmp:
        result=verify(Path(tmp),args.wait_build)
    result['fixtures_removed']=not Path(tmp).exists()
    (ROOT/'v170_upgrade_verification.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result),flush=True)
