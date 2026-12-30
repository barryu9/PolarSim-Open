"""Compatibility gate. Only local CLI execution can admit a program to a worker."""
from datetime import datetime,timezone
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

import numpy as np

from . import programs as registry
from .io_utils import atomic_json
from .program_registration import changes,check_update,record,registration

FILES = {'manifest.json':65536,'program.py':2*1024**2,'README.zh-CN.md':131072,'README.en.md':131072}
MAX_PACKAGE = 3*1024**2


def package_files(source):
    if isinstance(source,Path) and source.is_dir():
        files = {name:registry._read(source,name,limit) for name,limit in FILES.items() if (source/name).is_file()}
    else:
        if isinstance(source,bytes):
            size = len(source)
            source = BytesIO(source)
        else:
            size = source.stat().st_size
        if size>MAX_PACKAGE:
            raise ValueError('程序包上限为 3 MiB')
        files = {}
        parents = set()
        try:
            with zipfile.ZipFile(source) as archive:
                if len(archive.filelist)>12:
                    raise ValueError('一个压缩包只能包含一个程序版本')
                for entry in archive.infolist():
                    parts = entry.filename.rstrip('/').split('/')
                    if ('\\' in entry.filename or ':' in entry.filename or len(parts)>2
                            or any(v in ('','.','..') for v in parts)):
                        raise ValueError('程序包路径无效')
                    if entry.is_dir():
                        continue
                    name = parts[-1]
                    parents.add(tuple(parts[:-1]))
                    if (name not in FILES or name in files or len(parents)!=1 or entry.file_size>FILES[name]
                            or entry.flag_bits&1 or (entry.external_attr >> 16)&0o170000==0o120000):
                        raise ValueError('程序包存在无效、重复或过大的文件')
                    files[name] = archive.read(entry)
        except (zipfile.BadZipFile,RuntimeError,NotImplementedError,EOFError) as exc:
            raise ValueError('请选择可读取的程序 ZIP') from exc
    if not {'manifest.json','program.py'}.issubset(files):
        raise ValueError('缺少 manifest.json 或 program.py')
    try:
        m = json.loads(files['manifest.json'].decode('utf-8-sig'))
        key = registry._key(m['kind'],m['id'],m['version'])
    except (ValueError,KeyError,TypeError,UnicodeError,RecursionError) as exc:
        raise ValueError('程序清单不完整') from exc
    return key,files


def stage(base,source):
    key,files = package_files(source)
    target = base/key
    target.mkdir(parents=True,exist_ok=False)
    for name,data in files.items():
        (target/name).write_bytes(data)
    item,_ = registry._installed(*key.split('/'),docs=True,base=base,checked=False)
    return key,item


def _restore_state(source,key,item):
    """Never execute a different package under a version used by saved tasks."""
    destination=registry.directory()/key
    if destination.resolve()!=destination:
        raise ValueError('不安全的安装目录')
    if not destination.exists():
        return None
    previous=registration(key)
    if previous['installed']:
        raise ValueError('此版本目录已存在。请保留旧目录并使用新版本号')
    if (previous['sha256']!=item['sha256'] or package_files(destination)[1]!=package_files(source)[1]):
        raise ValueError('恢复已卸载版本时须导入原始文件，修改后请使用新版本号')
    registry._installed(*key.split('/'),docs=True)
    return previous['revision']


def stage_upload(store,data,previous_key=None,previous_sha256=None):
    """Never execute web uploads. Only the operator can start an admission probe."""
    if len(data)>MAX_PACKAGE:
        raise ValueError('程序包上限为 3 MiB')
    with tempfile.TemporaryDirectory(dir=store.root/'exports',prefix='definition-') as tmp:
        key,item = stage(Path(tmp),data)
        check_update(item,previous_key,previous_sha256)
        restoring=_restore_state(Path(tmp)/key,key,item)
    digest = hashlib.sha256(data).hexdigest()
    with store.lock:
        folder = store._safe(store.root/'exports'/'program-inbox')
        folder.mkdir(exist_ok=True)
        target = store._safe(folder/(digest+'.zip'),folder)
        if not target.exists():
            entries = list(folder.glob('*.zip'))
            if len(entries)>=64 or sum(p.stat().st_size for p in entries)+len(data)>48*1024**2:
                raise ValueError('待检查程序目录已满，请在服务器上清理已处理的包')
            with target.open('xb') as stream:
                stream.write(data)
    return dict(program=key,fingerprint=item['sha256'],archive_sha256=digest,
                operation='update' if previous_key else 'reinstall' if restoring else 'install',previous=previous_key,
                file='exports/program-inbox/'+target.name,status='awaiting_local_test')


def _test_code(program):
    from .model import normalize_code
    from .generator import generate
    if 'test_code' in program:
        return normalize_code(program['test_code'])
    family = program.get('families',['polar'])[0]
    if family=='x_uncoded':
        from .signal_chain_v1 import uncoded
        return uncoded(128)
    if family in ('ldpc','binary_linear'):
        c = generate(dict(design='ldpc_ira',parameters=dict(length=24,dimension=12)))
        return normalize_code(dict(c,family=family))
    if family in ('polar','pac','polar_subcode'):
        if family=='polar_subcode':
            return normalize_code(dict(N=16,profile=[3,5,6,7,9,10,11,12],support={'13':[3,6]}))
        return generate(dict(N=32,payload=16,family=family))
    raise ValueError('自定义码族须在译码器清单提供 test_code 示例')


def probe(kind,identity,version):
    from .generator import generate
    from .matrix_code import encode_message
    from .model import normalize_config,normalize_code
    from .decoder import run_chunk
    item,_ = registry._installed(kind,identity,version,docs=True,checked=False)
    key = registry._key(kind,identity,version)
    old = registry._probe
    registry._probe = (str(registry.directory()),key,item['sha256'])
    checks = ['manifest','module','defaults']
    try:
        cfg=None
        if kind=='waveform' or item.get('interface')=='iq-v1':
            from .signal_chain_v1 import uncoded
            code=uncoded(128)
            opts=dict(model=identity,version=version)
            cfg=normalize_config(dict(decoder='hard_bits',list_size=1,snrs=[1],seed='9223372036854775807',
                chunk_size=256,batch_size=256,adaptive=False,max_frames=256,
                waveform=opts if kind=='waveform' else dict(model='single_carrier'),
                channel=opts if kind=='channel' else dict(model='iq_loopback')),[code])
            checks+=['complex128_iq','finite','determinism','partial_batch']
            if kind=='waveform':checks.append('random_message_loopback')
        elif kind=='design':
            body = dict(design=identity,design_version=version)
            code = generate(body)
            other = generate(body)
            if (code['code_hash']!=other['code_hash'] or normalize_code(code)['code_hash']!=code['code_hash']
                    or code['metadata'].get('visualization')!=other['metadata'].get('visualization')
                    or code['metadata'].get('design_outputs')!=other['metadata'].get('design_outputs')):
                raise ValueError('设计器须在相同参数下返回一致的码定义和可视化')
            checks += ['canonical_code','determinism']
            if 'visualization' in code['metadata']:
                checks.append('visualization')
            module = registry._entry(kind,identity,version,item['sha256'],str(registry.directory()))
            if hasattr(module,'encode') and code['family'].startswith('x_'):
                messages = np.array([[0]*code['K'],[1]*code['K']],dtype=np.uint8)
                outputs = encode_message(code,messages)
                if outputs[0].any() or np.array_equal(outputs[0],outputs[1]):
                    raise ValueError('编码器全零码字或不同消息检查失败')
                if item.get('linear'):
                    rng=np.random.default_rng(63)
                    u,v=rng.integers(0,2,(2,5,code['K']),dtype=np.uint8)
                    if not np.array_equal(encode_message(code,u^v),encode_message(code,u)^encode_message(code,v)):
                        raise ValueError('声明为线性的编码器不满足可加性')
                    checks.append('linear_encoding')
                checks.append('binary_encoding')
        else:
            code = _test_code(item)
            config = dict(snrs=[0],seed='9223372036854775807',chunk_size=9,batch_size=4,list_size=1)
            if kind=='channel':
                config['channel'] = dict(model=identity,version=version)
                channel = registry.custom_channel(config['channel'])
                config.update(channel=channel,programs={'channel':registry.pin(item)})
                from .measurements import descriptors
                schema=descriptors('channel',item.get('outputs',[]))
                if schema:config['outputs']=dict(channel=schema)
                cfg=config
                def sample():
                    source = registry.channel_batches(config,code,0,2,18)
                    return np.vstack([source(0,4),source(4,4),source(8,1)])
                if not np.array_equal(sample(),sample()):
                    raise ValueError('相同输入的 LLR 应逐位一致')
                checks+=['llr_float64','shape','finite','determinism']
            else:
                config.update(decoder=identity,decoder_version=version)
                cfg = normalize_config(config,[code])
                llr = np.full((3,code['N']),40.,dtype=np.float64)
                worker = registry.PluginDecoder(cfg,code)
                flags,bits = worker.statistics(llr)
                if flags.any() or bits.any():
                    raise ValueError('无噪声全零码字检查失败')
                results = [run_chunk('check',code,cfg,0,2,9,18) for _ in range(2)]
                if any(not np.array_equal(results[0][k],results[1][k]) for k in ('packed','packed_bit_errors')):
                    raise ValueError('译码器无法重现相同输入的统计结果')
                checks+=['noiseless','fer_ber_consistency','partial_batch','determinism']
        if kind!='design':
            opts=registry.parameters(item,{})
            preview=registry.program_visual(item,code,opts)
            if preview is not None:
                if preview!=registry.program_visual(item,code,opts):
                    raise ValueError('程序可视化在相同参数下不一致')
                checks.append('visualization')
        if item.get('outputs'):checks.append('typed_outputs')
        from .batch_gate import run
        perf=run(item,code,cfg)
        checks+=['batch_prefix','performance']
        return dict(passed=True,performance=perf,protocol=registry.TEST_PROTOCOL,program=key,sha256=item['sha256'],
                    checks=checks,tested_at=datetime.now(timezone.utc).isoformat())
    finally:
        registry._probe=old


def install(source, *, verify_in_process=False, authorize=None, previous_key=None, previous_sha256=None, test_only=False):
    """Publish a fresh directory only after testing the exact bytes. Never replace versions."""
    if authorize:authorize()
    root = registry.directory()
    root.mkdir(exist_ok=True,parents=True)
    source = Path(str(source)).resolve()
    if source.is_file() and source.parent.name=='program-inbox':
        if source.stat().st_size>MAX_PACKAGE or hashlib.sha256(source.read_bytes()).hexdigest()!=source.stem:
            raise ValueError('待检查程序包的摘要不匹配')
    with tempfile.TemporaryDirectory(prefix='.testing-',dir=root) as tmp:
        base = Path(tmp).resolve()
        key,item = stage(base,source)
        destination = root/key
        with changes(root):
            check_update(item,previous_key,previous_sha256)
            restoring=_restore_state(base/key,key,item)
        before=package_files(base/key)[1]
        if verify_in_process:  # Tests only. The public launcher always uses a separate process.
            old = os.environ.get('POLARSIM_PROGRAM_DIR')
            try:
                os.environ['POLARSIM_PROGRAM_DIR'] = str(base)
                report = probe(*key.split('/'))
            finally:
                if old is None:
                    os.environ.pop('POLARSIM_PROGRAM_DIR',None)
                else:
                    os.environ['POLARSIM_PROGRAM_DIR']=old
        else:
            command = [sys.executable]
            if not getattr(sys,'frozen',False):
                command.append(str(Path(__file__).resolve().parents[1]/'launcher.py'))
            try:
                ran = subprocess.run([*command,'--program-probe',*key.split('/')],cwd=base,
                                     env=dict({k:v for k,v in os.environ.items() if k.upper() not in
                                          ('POLARSIM_API_TOKEN','POLARSIM_IMPORT_PASSWORD','POLARSIM_IMPORT_EMAIL')},
                                          POLARSIM_PROGRAM_DIR=str(base)),
                                     stdin=subprocess.DEVNULL,capture_output=True,timeout=60,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                raw = ran.stdout.decode('utf8',errors='replace').strip().splitlines()
                if ran.returncode or not raw:
                    raise ValueError('兼容性测试失败 '+(raw[-1] if raw else '子进程异常')[:500])
                report = json.loads(raw[-1])
            except subprocess.TimeoutExpired as exc:
                raise ValueError('兼容性测试超过 60 秒，未安装') from exc
        if report.get('passed') is not True or report['program']!=key or report['sha256']!=item['sha256']:
            raise ValueError('兼容性测试与当前程序不一致')
        atomic_json(base/key/'compatibility.json',report)
        registry._installed(*key.split('/'),docs=True,base=base)
        if authorize:authorize()
        with changes(root):
            check_update(item,previous_key,previous_sha256)
            if package_files(base/key)[1]!=before:
                raise ValueError('兼容性测试期间程序文件发生变化')
            if _restore_state(base/key,key,item)!=restoring:
                raise ValueError('程序注册状态已改变，请重新扫描')
            if test_only:
                return dict(report,operation='test',installed=False)
            if restoring:
                # The original manifest, source, documentation and receipt remain unchanged.
                record(key,item['sha256'],True)
            else:
                destination.parent.mkdir(parents=True,exist_ok=True)
                (base/key).rename(destination)
        return dict(report,operation='reinstall' if restoring else 'update' if previous_key else 'install')
