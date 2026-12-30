"""Exercise actual portable installers, then replay old and new samples with their original coverage."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import io
import json
import os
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


def verify(directory, wait_seconds, old='1.7.0', new='1.8.0', include_programs=False):
    assert __version__ == new
    old_ver=tuple(map(int,old.split('.')))
    install = directory/('PolarSim-Portable-Windows-x64' if old_ver==(1,0,0) else bundle(old).name)
    has_ber=old_ver>=(1,1,0)
    has_scl=old_ver>=(1,2,0)
    doppler=old_ver>=(1,4,0)
    segmented=old_ver>=(1,5,0)
    prior = Path(str(bundle(old))+'.zip')
    known = {'1.0.0':'be94d90f3b615a7695ea1bdfdaa2624cdf0b708f10dff80fbc420562e24ae9e7',
             '1.7.0':'4f4182397878f26ad9dc2bf49ba03ea4fc0910f26e34013f5a63b5c27afcbf11',
             '1.8.0':'e411e791747f6051b72f5d113f2b495a14259b9053aa8438b671e19fd6626ae2'}
    assert digest(prior) == (known[old] if old in known else Path(str(prior)+'.sha256').read_text('ascii').split()[0])
    with zipfile.ZipFile(prior) as archive:
        assert all((directory/member).resolve().is_relative_to(install.resolve()) for member in archive.namelist())
        archive.extractall(directory)
    assert not (install/'data').exists()
    assert digest(install/'app/PolarSim.exe')==json.loads((install/'VALIDATION.json').read_bytes())['executable_sha256']
    archive = Path(str(bundle(new))+'.zip')
    checksum = Path(str(archive)+'.sha256')
    data = install/'data'
    password = 'ui-upgrade-' + uuid.uuid4().hex
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    url = f'http://127.0.0.1:{port}'

    def script(name, *args):
        path=install/name
        if old_ver==(1,0,0) and name=='Install.ps1' and '-UpgradeZip' in args:
            # The original installer accepts only an unversioned ZIP root.
            # Use the new installer's supported external target mode instead.
            path=bundle(new)/name
            with zipfile.ZipFile(archive) as payload:
                assert path.read_bytes()==payload.read(bundle(new).name+'/'+name)
            assert install.resolve().is_relative_to(directory.resolve())
            args=(*args,'-TargetDirectory',install)
        command = [str(POWERSHELL), '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                   str(path), *map(str, args)]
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
            if include_programs:
                pending_config=dict(snrs=[-1],seed='9223372036854775807',adaptive=False,max_frames=40,
                                    chunk_size=8,batch_size=4)
                if doppler:
                    pending_config['channel']=dict(model='rayleigh',modulation='qpsk',fading='doppler',
                                                   episode_frames=4,sinusoids=8)
                [pending] = api(client, '/api/sequences/'+sequence+'/tasks/batch', dict(code_ids=[code['code_hash']],
                    list_sizes=[2],config=pending_config,start=False))
                assert pending['status']=='paused'
                if old_ver>=(2,5,0):
                    pair=api(client,'/api/comparisons',dict(name='Frozen comparison',start=False,
                        common=dict(code_id=code['code_hash'],max_frames=33,chunk_size=16,batch_size=8,timing=True),
                        variants=[dict(list_size=1),dict(list_size=2)]))
                    before=[api(client,'/api/tasks/'+t['id']) for t in api(client,'/api/sequences/'+pair['id'])['tasks']]
                if old_ver>=(2,6,0):
                    frozen_iq=api(client,'/api/experiments',dict(start=False,config=dict(source_bits=128,
                        waveform=dict(model='otfs',parameters=dict(modulation='qam16')),channel=dict(model='iq_echo'),
                        max_frames=35,adaptive=False,chunk_size=16,batch_size=7,snrs=[2])))
                    iq_id=api(client,'/api/sequences/'+frozen_iq['id'])['tasks'][0]['id']
                    iq_before=api(client,'/api/tasks/'+iq_id)
                    old_backup=client.post('/api/backups/sequences',json=dict(sequence_ids=[frozen_iq['id']]))
                    old_backup.raise_for_status()
                    old_iq_archive=old_backup.content
                    old_trace=api(client,'/api/signals/trace',dict(task_id=iq_id,frames=3))
                if old_ver>=(3,0,0):
                    reference=api(client,'/api/experiments',dict(start=True,config=dict(source_bits=32,
                        snrs=[0],channel=dict(model='llr-input',parameters=dict(source='ones',flips='1,4')),
                        seed='724',max_frames=17,adaptive=False,chunk_size=10,batch_size=4)))
                    ref_id=api(client,'/api/sequences/'+reference['id'])['tasks'][0]['id']
                    ref_before=complete(client,ref_id,17)
                    assert ref_before['points'][0]['bit_errors']==34
                    ref_bytes=export_records(client,ref_id)
                if old_ver>=(2,7,0):
                    template=api(client,'/api/templates',dict(name='Upgrade template',editable=['snrs','seed','budget'],
                        recipe=dict(config=dict(source_bits=125,waveform=dict(model='afdm'),snrs=[1],
                            seed='112',adaptive=False,max_frames=27,batch_size=8,chunk_size=17))))
                    template_path='/api/templates/'+template['id']
                    template_preview=api(client,template_path+'/preview',dict(start=False))
            previous = export_records(client,task_id)
            assert len(previous)==4
        script('SafeStop.ps1','-NoPause')
        original = hashes(data)
        portable_settings = (install/'portable.json').read_bytes()
        psg = {p:p.read_bytes() for p in data.rglob('*.psg')}
        loose={k:v for k,v in original.items() if '/chunks/' in k and k.endswith(('.json','.npz'))}
        assert bool(psg)==segmented
        if not segmented:assert len(loose)==8
        print(f'v{old} fixture stopped with 32 committed frames.', flush=True)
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
        assert (install/'portable.json').read_bytes() == portable_settings
        executable = digest(install/'app/PolarSim.exe')
        assert executable == digest(bundle(new)/'app/PolarSim.exe')
        assert json.loads((install/'VERSION.json').read_text('utf-8'))['version'] == new
        if include_programs:
            reports=[]
            if tuple(map(int,new.split('.'))) >= (2,2,0):
                target=ROOT/'examples/programs/channel/bsc_demo/1.0.0'
                denied=subprocess.run([install/'app/PolarSim.exe','--program-import',target],capture_output=True,
                            stdin=subprocess.DEVNULL,env=dict(os.environ,POLARSIM_IMPORT_PASSWORD='wrong'),timeout=40)
                assert denied.returncode and not json.loads(denied.stdout.decode('utf8').splitlines()[-1])['passed']
            for path in (ROOT/'examples/programs').glob('*/*/*/manifest.json'):
                ran=subprocess.run([install/'app/PolarSim.exe','--program-import',path.parent],capture_output=True,
                                   env=dict(os.environ,POLARSIM_IMPORT_PASSWORD=password),timeout=90)
                assert ran.returncode==0, (ran.stdout+ran.stderr).decode('utf8',errors='replace')[-1000:]
                reports.append(json.loads(ran.stdout.decode('utf8').strip().splitlines()[-1]))
            assert len(reports)==8 and all(r['passed'] and 'performance' in r for r in reports)
        script('SafeStart.ps1','-NoBrowser')
        assets = {'/':'index.html','/theme.css':'theme.css','/overview.css':'overview.css',
                  '/overview.js':'overview.js','/shell.js':'shell.js','/workpages.css':'workpages.css',
                  '/workpages.js':'workpages.js','/polarsim.svg':'polarsim.svg','/help':'help.html',
                  '/api/docs':'api.html','/doc-theme.css':'doc-theme.css','/guide.js':'guide.js',
                  '/api/guide-index.js':'guide-index.js','/api/guide-index.en.js':'guide-index.en.js',
                  '/tokens.js':'tokens.js','/tokens.css':'tokens.css',
                  '/api/mcp/guide':'mcp.html','/api/mcp/guide?lang=en':'mcp.en.html',
                  '/templates':'index.html','/templates.js':'templates.js','/templates.css':'templates.css',
                  '/api/signals/contract':'waveforms.html','/api/signals/contract?lang=en':'waveforms.en.html',
                  '/help?lang=en':'help.en.html','/api/docs?lang=en':'api.en.html',
                  '/generator':'index.html','/locale.js':'locale.js','/interface.js':'interface.js',
                  '/design.css':'design.css','/design.js':'design.js',
                  '/monitor.css':'monitor.css','/monitor.js':'monitor.js'}
        if include_programs:
            assets.update({'/programs':'index.html','/programs.css':'programs.css','/programs.js':'programs.js',
                           '/api/programs/contract':'programs.html','/api/programs/contract?lang=en':'programs.en.html'})
        extra = {'compatibility_tests':reports} if include_programs else {}
        with login() as client:
            assert api(client,'/api/health')['version'] == new
            for route,name in assets.items():
                response = client.get(route)
                response.raise_for_status()
                assert sha256(response.content).hexdigest()==digest(ROOT/'polar_sim/static'/name), name
            assert export_records(client,task_id) == previous
            point = api(client,'/api/tasks/'+task_id)['points'][0]
            counters=['frames','errors','FER']
            if has_ber:counters+=['BER','bit_errors','bit_total']
            else:assert point.get('BER') is None and not point.get('ber_frames')
            if has_scl:counters+=list(COUNTERS)
            else:assert not point.get('scl_frames')
            assert all(point[k]==oldtask['points'][0][k] for k in counters)
            api(client, '/api/tasks/'+task_id+'/budget', {'budget':{'max_frames':96}})
            after = complete(client,task_id,96)
            assert export_records(client,task_id)[:4] == previous
            if include_programs:
                assert after['document']['sampling_hash']==oldtask['document']['sampling_hash']
                api(client,'/api/tasks/'+pending['id']+'/resume',{})
                finished = complete(client,pending['id'],40)
                assert finished['document']['sampling_hash']==pending['document']['sampling_hash']
                assert finished['config']['seed']=='9223372036854775807'
                for designer,decoder,channel in [('ldpc_ira','ldpc_minsum',{'model':'awgn'}),
                        ('repeat_demo','sum_demo',dict(model='bsc_demo',version='1.0.0',parameters={'p':.25}))]:
                    new_code=api(client,'/api/codes/generate',dict(design=designer,design_version='1.0.0',save=True))
                    [job]=api(client,'/api/sequences/'+sequence+'/tasks/batch',dict(code_ids=[new_code['code_hash']],
                        list_sizes=[1],config=dict(snrs=[0],decoder=decoder,decoder_version='1.0.0',channel=channel,
                        seed=91,adaptive=False,max_frames=96,chunk_size=32,batch_size=8),start=True))
                    ready=complete(client,job['id'],96)
                    assert ready['points'][0]['bit_total']==96*new_code['payload']
                    assert ready['points'][0]['errors']>0
                    extra[designer]=dict(decoder=decoder,frames=ready['total_frames'],errors=ready['total_errors'])
                sample=api(client,'/api/codes/generate',dict(design='repeat_demo',design_version='1.1.0',save=True))
                [stats_job]=api(client,'/api/sequences/'+sequence+'/tasks/batch',dict(code_ids=[sample['code_hash']],
                    list_sizes=[1],config=dict(snrs=[0],decoder='sum_demo',decoder_version='1.1.0',
                    channel=dict(model='bsc_demo',version='1.1.0',parameters={'p':.32}),timing=dict(warmup=1,repeats=2),
                    seed=96,adaptive=False,max_frames=97,chunk_size=32,batch_size=7),start=True))
                complete(client,stats_job['id'],97)
                stats_url='/api/tasks/'+stats_job['id']+'/statistics'
                observed=api(client,stats_url)['points'][0]['metrics']
                for k in ('channel.flips','decoder.margin','design.distance','decoder.time_us','FER','BER'):
                    assert observed[k]['complete'] and observed[k]['value'] is not None
                extra['measurements']=observed
                if old_ver>=(2,5,0):
                    api(client,'/api/sequences/'+pair['id']+'/resume',{})
                    for prev in before:
                        current=complete(client,prev['id'],33)
                        assert current['document']['sampling_hash']==prev['document']['sampling_hash']
                    prior_result=api(client,'/api/comparisons/'+pair['id'])
                    assert all(s['points'][0]['metrics']['decoder.time_us']['ratio'] for s in prior_result['series'])
                    extra['old_comparison_frames']=66
                if old_ver>=(2,6,0):
                    api(client,'/api/tasks/'+iq_before['id']+'/resume',{})
                    current_iq=complete(client,iq_before['id'],35)
                    assert current_iq['document']['sampling_hash']==iq_before['document']['sampling_hash']
                    extra['old_otfs_frames']=35
                    assert api(client,'/api/signals/trace',dict(task_id=iq_id,frames=3))==old_trace
                    codes_before=api(client,'/api/codes')
                    restore_url='/api/backups/restore'
                    check=client.post(restore_url+'?preview=true',content=old_iq_archive,
                                      headers={'Content-Type':'application/zip'})
                    check.raise_for_status()
                    restored=api(client,restore_url+'/confirm',{k:check.json()[k] for k in ('token','sha256')})
                    assert len(restored['restored'])==1 and restored['restored'][0]['id']!=frozen_iq['id']
                    assert api(client,'/api/codes')==codes_before
                    clone=api(client,'/api/sequences/'+restored['restored'][0]['id'])['tasks'][0]
                    assert clone['status']=='paused' and clone['id']!=iq_id
                    assert api(client,'/api/signals/trace',dict(task_id=clone['id'],frames=3))==old_trace
                    api(client,'/api/tasks/'+clone['id']+'/resume',{})
                    rerun=complete(client,clone['id'],35)
                    for field in ('errors','bit_errors','bit_total','FER','BER'):
                        assert rerun['points'][0][field]==current_iq['points'][0][field]
                    extra['restored_uncoded_backup_and_trace']=True
                if old_ver>=(3,0,0):
                    assert export_records(client,ref_id)==ref_bytes
                    api(client,'/api/tasks/'+ref_id+'/budget',dict(budget=dict(max_frames=37)))
                    ref_after=complete(client,ref_id,37)
                    assert ref_after['document']['sampling_hash']==ref_before['document']['sampling_hash']
                    assert export_records(client,ref_id)[:len(ref_bytes)]==ref_bytes
                    point=ref_after['points'][0]
                    assert (point['bit_errors'],point['bit_total'],point['BER'])==(74,1184,.0625)
                    extra['controlled_input_frames']=[17,37]
                if old_ver>=(2,7,0):
                    recovered=api(client,template_path)
                    assert all(recovered[k]==template[k] for k in template)
                    preview=api(client,template_path+'/preview',dict(start=False))
                    assert preview['template']==template_preview['template']
                    series=api(client,template_path+'/create',dict(start=True))
                    t=api(client,'/api/sequences/'+series['id'])['tasks'][0]
                    assert complete(client,t['id'],27)['config']['channel']['waveform']['model']=='afdm'
                    extra['template_version_preserved']=True
                iq_seq=api(client,'/api/experiments',dict(start=True,config=dict(source_bits=128,snrs=[1],
                    waveform=dict(model='bpsk_iq_demo',version='1.0.0'),
                    channel=dict(model='iq_noise_demo',version='1.0.0'),timing=True,
                    max_frames=73,adaptive=False,chunk_size=32,batch_size=7)))
                iq_job=api(client,'/api/sequences/'+iq_seq['id'])['tasks'][0]
                complete(client,iq_job['id'],73)
                iq_stats=api(client,'/api/tasks/'+iq_job['id']+'/statistics')['points'][0]['metrics']
                for field in ('waveform.swing','channel.noise','waveform.time_us','FER','BER'):
                    assert iq_stats[field]['complete'] and iq_stats[field]['frames']==73
                extra['third_party_iq_frames']=73
                # A paused job, archival replay and historical trace must load
                # the exact same version even after it leaves the shared catalog.
                url='/api/programs/uninstall'
                selected=next(p for p in api(client,'/api/programs')['items'] if p['id']=='bpsk_iq_demo')
                paused=api(client,'/api/experiments',dict(start=False,config=dict(source_bits=128,snrs=[1],
                    waveform=dict(model='bpsk_iq_demo',version='1.0.0'),channel=dict(model='iq_loopback'),
                    max_frames=21,adaptive=False,chunk_size=10,batch_size=4)))
                old_id=api(client,'/api/sequences/'+paused['id'])['tasks'][0]['id']
                intent=api(client,url+'/preview',selected)
                removed=api(client,url,dict(selected,token=intent['token'],confirm=selected['key']))
                assert not removed['installed'] and removed['retains_runtime']
                assert not any(i['id']=='bpsk_iq_demo' for i in api(client,'/api/programs')['items'])
                api(client,'/api/tasks/'+old_id+'/resume',{})
                complete(client,old_id,21)
                assert api(client,'/api/signals/trace',dict(task_id=old_id,frames=2))['samples']['tx']
                extra['uninstalled_waveform_resumed']=21
                extra['old_paused_task_finished']=True
                extra['old_sampling_hashes_unchanged']=True
                extra['old_qpsk_doppler_frames' if doppler else 'old_paused_awgn_frames']=finished['total_frames']
                if tuple(map(int,new.split('.'))) >= (2,1,0):
                    for key in (pending['id'],job['id'],stats_job['id'],iq_job['id']):
                        archive_url='/api/tasks/'+key+'/archive'
                        reference=export_records(client,key)
                        for action in ('statistics','restore','compressed','restore'):
                            # Streaming downloads can finish on the client just before
                            # the server releases its read lease. Retry preview only.
                            for attempt in range(50):
                                response=client.post(archive_url+'/preview',json=dict(action=action))
                                if response.is_success or '任务在计算、校验、备份或导出中' not in response.text:break
                                time.sleep(.1)
                            assert response.is_success,response.text[:500]
                            intent=response.json()
                            saved=api(client,archive_url,dict(token=intent['token'],action=action,confirm_delete=True,confirm_name=intent['name']))
                            for _ in range(200):
                                state=api(client,'/api/archives/jobs/'+saved['id'])
                                if state['status'] not in ('queued','running'):break
                                time.sleep(.1)
                            assert state['status']=='completed',state
                            if action=='compressed':
                                payload=client.get(archive_url+'/download')
                                assert payload.is_success and sha256(payload.content).hexdigest()==state['archive']['sha256']
                            if action=='restore':assert reference==export_records(client,key)
                    assert api(client,stats_url)['points'][0]['metrics']==observed
                    assert api(client,'/api/tasks/'+iq_job['id']+'/statistics')['points'][0]['metrics']==iq_stats
                    extra['checked_archive_replay']=['old_qpsk_doppler' if doppler else 'old_paused_awgn','third_party_channel_and_decoder','third_party_iq']
                    same=ROOT/'examples/programs/waveform/bpsk_iq_demo/1.0.0'
                    again=subprocess.run([install/'app/PolarSim.exe','--program-import',same],capture_output=True,
                                 env=dict(os.environ,POLARSIM_IMPORT_PASSWORD=password,POLARSIM_IMPORT_EMAIL=''),timeout=90)
                    assert again.returncode==0,again.stdout.decode('utf8','replace')[-500:]
                    restored=next(p for p in api(client,'/api/programs')['items'] if p['id']=='bpsk_iq_demo')
                    assert restored['sha256']==selected['sha256']
                    extra['reinstall_same_fingerprint']=restored['sha256']
        script('SafeStop.ps1','-NoPause')
        assert all(path.read_bytes().startswith(old_bytes) for path,old_bytes in psg.items())
        assert all(digest(data/name)==checksum for name,checksum in loose.items())
        store = Store(data)
        assert store.audit_task(task_id,'full')['chunks'] == 12
        if include_programs:
            assert store.audit_task(pending['id'],'full')['chunks']==5
            for i in range(5):
                record=store.chunk_record(pending['id'],i)
                result=run_chunk(pending['id'],code,finished['config'],0,i,8,i*8)
                with np.load(io.BytesIO(record.archive_bytes()),allow_pickle=False) as sample:
                    assert sample['packed_errors'].tobytes()==result['packed'].tobytes()
                    assert sample['bit_errors'].tobytes()==result['packed_bit_errors'].tobytes()
                    assert sample['scl_errors'].tobytes()==result['scl_records'].tobytes()
        total_errors = bit_errors = 0
        for i in range(12):
            record = store.chunk_record(task_id,i)
            sample = run_chunk(task_id, code, after['config'], 0, i, 8, i*8)
            with np.load(io.BytesIO(record.archive_bytes()),allow_pickle=False) as arrays:
                np.testing.assert_array_equal(arrays['packed_errors'],sample['packed'])
                assert ('bit_errors' in arrays)==(has_ber or i>=4)
                assert ('scl_errors' in arrays)==(has_scl or i>=4)
                if has_ber or i>=4:
                    np.testing.assert_array_equal(arrays['bit_errors'],sample['packed_bit_errors'])
                    bit_errors+=sample['bit_errors']
                if has_scl or i>=4:
                    assert arrays['scl_errors'].tobytes()==sample['scl_records'].tobytes()
            meta=record.metadata()
            if has_scl or i>=4:assert all(meta[k]==sample[k] for k in COUNTERS)
            total_errors+=sample['errors']
        final=after['points'][0]
        ber_frames=96 if has_ber else 64
        scl_frames=96 if has_scl else 64
        assert final['FER']==total_errors/96
        assert final['BER']==bit_errors/(ber_frames*code['payload'])
        assert final['bit_total']==ber_frames*code['payload'] and final['ber_frames']==ber_frames
        assert final['scl_frames']==scl_frames and final['scl_complete']==has_scl and final['ber_complete']==has_ber
        installer=(f'v{new} Install.ps1 -UpgradeZip -TargetDirectory' if old_ver==(1,0,0)
                   else f'v{old} Install.ps1 -UpgradeZip')
        return dict(version=new,passed=True,executable_sha256=executable,upgraded_from=old,
                    installer=installer,**extra,data_files_sha256_unchanged=len(original),
                    original_loose_files_unchanged=len(loose),legacy_archive_sha256=digest(prior),
                    original_chunk_archive_hashes_unchanged=len(previous),original_segment_prefixes_unchanged=len(psg),
                    portable_settings_unchanged=True, old_credentials_accepted=True,http_response_assets_verified=assets,initial_frames=32,
                    final_frames=96,full_audit_chunks=12,replayed_fer_ber_scl_frames=min(ber_frames,scl_frames),
                    replayed_fer_frames=96,replayed_ber_frames=ber_frames,replayed_scl_frames=scl_frames,
                    frame_errors=total_errors,bit_errors=bit_errors)
    finally:
        if (data/'local_control.json').is_file():
            script('SafeStop.ps1','-NoPause')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait-build',type=int,default=0)
    args=parser.parse_args()
    with TemporaryDirectory(dir=ROOT,prefix='.v180-upgrade-') as tmp:
        result=verify(Path(tmp),args.wait_build)
    result['fixtures_removed']=not Path(tmp).exists()
    (ROOT/'v180_upgrade_verification.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result),flush=True)
