"""Actual 1.4.0 -> 1.5.0 portable upgrade; immutable old samples and new diagnostics."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,hashlib,io,json,os,subprocess,time,zipfile
import httpx
from polar_sim import __version__
from polar_sim.scl_diagnostics import COUNTERS
from polar_sim.channels import channel_key
from polar_sim.decoder import run_chunk
import numpy as np

ROOT=Path(__file__).resolve().parent;BUNDLE=ROOT/f'release/PolarSim-v{__version__}-Portable-Windows-x64'
PS=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
report=dict(version=__version__,passed=False,executable_sha256=hashlib.sha256((BUNDLE/'app/PolarSim.exe').read_bytes()).hexdigest(),cases=[])
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
for prior,port in [('1.4.0',8796)]:
    with TemporaryDirectory(dir=ROOT, prefix=f'.v150_upgrade-old {prior} with spaces ') as scratch:
        base=Path(scratch)
        with zipfile.ZipFile(ROOT/f'release/PolarSim-v{prior}-Portable-Windows-x64.zip') as z:z.extractall(base)
        install=next(base.glob('*/Install.ps1')).parent;data=install/'data'
        def ps(script,*args):
            value=subprocess.run([str(PS),'-NoProfile','-ExecutionPolicy','Bypass','-File',str(script),*map(str,args)],capture_output=True,timeout=240)
            with (base/'upgrade.log').open('ab') as f:f.write(value.stdout+value.stderr)
            assert value.returncode==0,(script,value.stdout.decode('utf-8',errors='replace'),value.stderr)
        def api(c,path,body=None):
            r=c.get(path) if body is None else c.post(path,json=body);assert r.is_success,(path,r.text);return r.json()
        @contextmanager
        def login():
            with httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=90) as c:
                c.headers['X-CSRF-Token']=api(c,'/api/auth/login',dict(password='UpgradeTest!2026'))['csrf'];yield c
        def wait(c,identity,n):
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                t=api(c,'/api/tasks/'+identity);assert t['status']!='failed',t.get('error')
                if t['total_frames']==n and t['status']=='completed':return t
                time.sleep(.1)
            raise AssertionError('task timed out')
        def hashes():return {p.relative_to(data).as_posix():sha(p) for p in data.rglob('*') if p.is_file()}
        case=dict(prior=prior)
        try:
            ps(install/'Install.ps1','-NoStart','-Port',port);ps(install/'SafeStart.ps1','-NoBrowser')
            with httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=90) as c:
                token=json.loads((data/'first_login.json').read_text(encoding='utf-8'))['setup_token']
                api(c,'/api/auth/setup',dict(token=token,password='UpgradeTest!2026'))
            with login() as c:
                api(c,'/api/resources',dict(mode='process',workers=2,core_count=2,max_active_sequences=1))
                codes=[api(c,'/api/codes/generate',dict(N=32,payload=16,method='pw',save=True))]
                codes.append(api(c,'/api/codes/generate',dict(N=32,payload=13,crc=dict(width=3,polynomial='0xb'),
                    family='pac',systematic=True,bit_reversal=True,save=True)))
                seq=api(c,'/api/sequences',dict(name='Real old format '+prior))
                tasks=api(c,'/api/sequences/'+seq['id']+'/tasks/batch',dict(code_ids=[x['code_hash'] for x in codes],list_sizes=[8],
                    channels=[dict(model='awgn'),dict(model='shadowed_rician',K_dB=3,m=.7,fading='block',block_symbols=3)],
                    config=dict(snrs=[-2],seed='73',adaptive=False,max_frames=64,chunk_size=8,batch_size=3),start=True))
                old=[wait(c,t['id'],64) for t in tasks]
                backup=c.post('/api/backups/sequences',json=dict(sequence_ids=[seq['id']]));assert backup.is_success,backup.text
                old_backup=backup.content
            ps(install/'SafeStop.ps1','-NoPause');before=hashes()
            immutable={n:h for n,h in before.items() if '/chunks/' in n or n.endswith('/code.json') or '/fer' in n}
            old_exe=sha(install/'app/PolarSim.exe')
            ps(BUNDLE/'Install.ps1','-UpgradeZip',Path(str(BUNDLE)+'.zip'),'-TargetDirectory',install,'-NoStart')
            assert hashes()==before,'Upgrade modified existing data before startup'
            assert sha(next((install/'versions').glob('v'+prior+'_*/app/PolarSim.exe')))==old_exe
            assert sha(install/'app/PolarSim.exe')==report['executable_sha256']
            ps(install/'SafeStart.ps1','-NoBrowser')
            with login() as c:
                assert api(c,'/api/health')['version']==__version__
                assert api(c,'/api/system')['runtime']['resources']['scheduling']=='legacy'
                restore=c.post('/api/backups/restore',content=old_backup,headers={'content-type':'application/zip'});assert restore.is_success,restore.text
                restored=restore.json()['restored'][0]
                assert all(t['points'][0].get('scl_frames')==(64 if prior in ('1.2.0','1.2.1','1.2.2','1.3.0','1.4.0') else None) for t in restored['tasks'])
                for t in old:
                    current=api(c,'/api/tasks/'+t['id']);point=current['points'][0]
                    assert point.get('scl_frames')==(64 if prior in ('1.2.0','1.2.1','1.2.2','1.3.0','1.4.0') else None)
                    assert point.get('bit_errors')==t['points'][0].get('bit_errors')
                    assert current['document']['sampling_hash']==t['document']['sampling_hash']
                    api(c,'/api/tasks/'+t['id']+'/budget',dict(budget=dict(max_frames=128)))
                new=[wait(c,t['id'],128) for t in old]
                for t in new:
                    p=t['points'][0];assert p['scl_frames']==(128 if prior in ('1.2.0','1.2.1','1.2.2','1.3.0','1.4.0') else 64) and p['scl_complete']==(prior in ('1.2.0','1.2.1','1.2.2','1.3.0','1.4.0'))
                    assert p['scl_errors']==p['scl_pruned']+p['scl_competition']
                    assert p['ber_frames']==(128 if prior!='1.0.0' else 64)
                    folder=data/t['relative_folder']
                    for marker in sorted(folder.joinpath('chunks').glob(t['id']+'_*.json')):
                        meta=json.loads(marker.read_text(encoding='utf-8'))
                        reference=run_chunk(t['id'],t['codes'][0],t['config'],0,meta['chunk'],meta['frames'])
                        with np.load(marker.with_suffix('.npz'),allow_pickle=False) as a:
                            np.testing.assert_array_equal(a['packed_errors'],reference['packed'])
                            np.testing.assert_array_equal(a['bit_errors'],reference['packed_bit_errors'])
                    error_export=c.get('/api/tasks/'+t['id']+'/scl-errors.csv');assert error_export.is_success
                    assert 'best_valid_log_likelihood_ratio' in error_export.text
                backup=c.post('/api/backups/sequences',json=dict(sequence_ids=[seq['id']]));assert backup.is_success
                restore=c.post('/api/backups/restore',content=backup.content,headers={'content-type':'application/zip'});assert restore.is_success,restore.text
                restored=restore.json()['restored'][0]
                if (ROOT/'verify_web_v150.cjs').exists():
                    browser=subprocess.run(['node',str(ROOT/'verify_web_v150.cjs'),str(port),str(base/'browser'),seq['id']],capture_output=True,timeout=80)
                    assert browser.returncode==0,(browser.stdout,browser.stderr)
                    case['browser']=json.loads(browser.stdout)
                expected={(t['codes'][0]['code_hash'],channel_key(t['config'].get('channel'))):t['points'][0] for t in new}
                for t in restored['tasks']:
                    p=t['points'][0];assert all(p[k]==expected[(t['codes'][0]['code_hash'],channel_key(t['config'].get('channel')))][k] for k in COUNTERS)
            ps(install/'SafeStop.ps1','-NoPause');assert all(hashes()[n]==h for n,h in immutable.items())
            from polar_sim.store import Store
            offline=Store(data)
            for task in new:
                assert any((data/task['relative_folder']/'chunks').glob(task['id']+'_*.psg'))
                for i in range(task['points'][0]['next_chunk']):
                    record=offline.chunk_record(task['id'],i)
                    meta=record.metadata()
                    reference=run_chunk(task['id'],task['codes'][0],task['config'],0,i,meta['frames'])
                    with np.load(io.BytesIO(record.archive_bytes()),allow_pickle=False) as a:
                        np.testing.assert_array_equal(a['packed_errors'],reference['packed'])
                        np.testing.assert_array_equal(a['bit_errors'],reference['packed_bit_errors'])
                        assert a['scl_errors'].tobytes()==reference['scl_records'].tobytes()
            case.update(passed=True,old_data_all_files_preserved_during_upgrade=True,immutable_old_files=len(immutable),
                        old_backup_restored=True,mixed_diagnostics_backup_restored=True,new_diagnostic_frames_per_task=64,
                        old_sampling_hash_unchanged=True,systematic_bit_reversal_resumed=prior!='1.0.0',rollback_program_retained=True)
            report['cases'].append(case)
            print(json.dumps(case),flush=True)
        finally:
            if (data/'local_control.json').exists():ps(install/'SafeStop.ps1','-NoPause')
report['passed']=True
(ROOT/'v150_upgrade_verification.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')

