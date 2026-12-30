"""Versioned, locally installed, trusted channel and decoder adapters.

Discovery is data-only. A worker executes only a freshly verified source image
from the fixed installation tree. No request or backup can supply executable bytes.
"""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import sys
import types

import numpy as np

from .model import digest, integer

IDENTITY = re.compile(r'[a-z][a-z0-9_]{0,47}\Z')
VERSION = re.compile(r'(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}\Z')
HASH = re.compile(r'[0-9a-f]{64}\Z')
KINDS = ('channel', 'decoder', 'design', 'waveform')
BUILTIN_VERSION = '1.0.0'
TEST_PROTOCOL = 2
# Only the dedicated CLI probe process can run a staged package before publication.
_probe = None


@lru_cache(8)
def _resolved(root):
    return Path(root).resolve()


def directory():
    base = Path(sys.executable).parent.parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]
    return _resolved(os.path.abspath(os.environ.get('POLARSIM_PROGRAM_DIR') or base/'programs'))


def _key(kind, identity, version):
    if (kind not in KINDS or not isinstance(identity, str) or
            (not IDENTITY.fullmatch(identity) and (kind,identity)!=('channel','llr-input'))
            or not isinstance(version, str) or not VERSION.fullmatch(version)):
        raise ValueError('程序 ID 或版本号无效，应使用小写程序名和三段数字版本')
    return f'{kind}/{identity}/{version}'


def parameter(key, label, en, default, low=None, high=None, choices=None, **kw):
    field = dict(key=key, label=label, label_en=en, default=default,
                 type='enum' if choices else 'integer' if type(default) is int else 'number', **kw)
    if choices:
        field['choices'] = choices
    else:
        field.update(min=low, max=high)
    return field


@lru_cache(1)
def builtins():
    from .channels import NAMES
    from .decoder import DIAGNOSTICS_KERNEL_SHA256, METRICS_KERNEL_SHA256
    from .fading_v1 import SAMPLER_SHA256 as v1
    from .fading_v2 import SAMPLER_SHA256 as v2
    result = {}
    for name, title in NAMES.items():
        fields = [parameter('modulation','调制','Modulation','bpsk',choices=['bpsk','qpsk'])]
        if name != 'awgn':
            fields += [parameter('fading','衰落方式','Fading','frame',choices=['frame','symbol','block','doppler']),
                       parameter('block_symbols','每块符号数','Symbols per block',2,1,16384,when={'fading':'block'})]
            if name in ('rician','shadowed_rician'):
                fields.append(parameter('K_dB','莱斯因子 (dB)','K factor (dB)',10.,-60,60))
            if name in ('shadowed_rician','nakagami'):
                fields.append(parameter('m','形状参数 m','Shape m',1.,.5 if name=='nakagami' else .01,1000))
            when = dict(fading='doppler')
            fields += [parameter('symbol_rate_hz','符号率 (Hz)','Symbol rate (Hz)',1e6,1,1e9,when=when),
                       parameter('max_doppler_hz','最大多普勒 (Hz)','Max Doppler (Hz)',1000.,0,2.5e8,when=when),
                       parameter('episode_frames','每片段帧数','Frames per episode',16,1,1024,when=when),
                       parameter('sinusoids','正弦分量数（偶数）','Sinusoids (even)',32,8,128,when=when,step=2)]
            if name in ('rician','shadowed_rician'):
                fields.append(parameter('los_doppler_hz','直射频移 (Hz)','LOS Doppler (Hz)',0.,-2.5e8,2.5e8,when=when))
        note = {
            'awgn':('加性白高斯噪声。BPSK 沿用旧随机流。','Additive white Gaussian noise. BPSK retains the original stream.'),
            'rayleigh':('无直射分量的瑞利衰落。','Rayleigh fading without a line-of-sight component.'),
            'rician':('K 表示直射与散射功率比，单位 dB。','K is the LOS-to-scattered power ratio in dB.'),
            'shadowed_rician':('用 K 和 m 指定直射功率与阴影形状。','K and m control line-of-sight power and shadowing.'),
            'nakagami':('m 从 0.5 起，控制包络起伏。','m starts at 0.5 and controls envelope fluctuations.')
        }[name]
        zh = '采用全零码字、理想 CSI 和单位平均功率，Eb/N₀ 按净信息位计算。支持 BPSK 和 Gray QPSK。'
        en = 'All-zero word, perfect CSI and unit mean power. Eb/N₀ uses net payload bits. BPSK and Gray QPSK are available.'
        if name != 'awgn':
            zh += '\n块长不超过一帧符号数。多普勒频率绝对值不超过符号率的四分之一，片段之间独立。'
            en += '\nBlocks cannot exceed one frame of symbols. Absolute Doppler is limited to one quarter of the symbol rate. Episodes are independent.'
        result['channel',name] = dict(kind='channel',id=name,name=title,version=BUILTIN_VERSION,api=1,
            builtin=True,parameters=fields,readme={'zh-CN':note[0]+'\n'+zh,'en':note[1]+'\n'+en},
            sha256=digest(['channel',name,BUILTIN_VERSION,'legacy_awgn',v1,v2]))
    result['decoder','scl_fast'] = dict(kind='decoder',id='scl_fast',name='SCL · C++',version=BUILTIN_VERSION,
        api=1,builtin=True,parameters=[],max_list_size=1024,
        sha256=digest(['scl_fast',BUILTIN_VERSION,METRICS_KERNEL_SHA256,DIAGNOSTICS_KERNEL_SHA256]),
        readme={'zh-CN':'双精度 min-sum 列表译码。任务中可设置 L（1～1024），L=1 对应单路径。支持 CRC、系统码、比特逆序和逐帧 SCL 错误诊断。大 L 会增加内存和计算时间。',
                'en':'Double-precision min-sum list decoding. Set L from 1 to 1024 per task. L=1 selects one path. Supports CRC, systematic codes, bit reversal and per-frame SCL diagnostics. Larger lists use more memory and time.'})
    polar_families = ['polar','pac','polar_subcode']
    result['decoder','scl_fast']['families'] = polar_families
    reference = sha256((Path(__file__).parent/'linear_codes.py').read_bytes()).hexdigest()
    result['decoder','ldpc_minsum'] = dict(kind='decoder',id='ldpc_minsum',name='LDPC · Normalized min-sum',
        version=BUILTIN_VERSION,api=1,builtin=True,max_list_size=1,families=['ldpc','binary_linear'],
        parameters=[parameter('iterations','最大迭代次数','Max iterations',20,1,200),
                    parameter('scale','归一化系数','Scale',.8,.1,1.)],
        sha256=digest(['ldpc_minsum',BUILTIN_VERSION,reference]),
        readme={'zh-CN':'二元稀疏校验矩阵上的归一化最小和译码。按校验方程逐帧提前停止，用系统位统计 FER 和 BER。无列表参数，L 固定为 1。',
                'en':'Flooding normalized min-sum over binary checks. Stop at the first valid syndrome per word. FER and BER use systematic bits. No list, L is 1.'})
    result['design','polar_design'] = dict(kind='design',id='polar_design',name='Polar · PAC · CRC · eBCH',
        version=BUILTIN_VERSION,api=1,builtin=True,parameters=[],families=polar_families,
        sha256=digest(['polar_design',BUILTIN_VERSION,'causal_GF2']),
        readme={'zh-CN':'在码生成器选择 PW、RM、GA、BEC 或 5G NR 母码可靠度，再配置 CRC、PAC、动态冻结或 eBCH 约束。已有自由位和矩阵可直接导入。',
                'en':'Use PW, RM, GA, BEC or the 5G NR mother-code reliability sequence. Add CRC, PAC, dynamic frozen constraints or eBCH. Existing profiles and matrices can also be imported.'})
    result['design','ldpc_ira'] = dict(kind='design',id='ldpc_ira',name='IRA-LDPC',version=BUILTIN_VERSION,
        api=1,builtin=True,families=['ldpc'],sha256=digest(['ldpc_ira',BUILTIN_VERSION,reference]),
        parameters=[parameter('length','码长 N','Length N',128,4,8192),
                    parameter('dimension','信息位 K','Dimension K',64,1,8190),
                    parameter('degree','信息位目标度数','Target information degree',3,2,16),
                    parameter('seed','构造种子','Construction seed',42,0,4294967295)],
        readme={'zh-CN':'构造 H = [A | B]，A 为按种子选取的稀疏连接，B 为下双对角累加器。若第一行仅有校验位会补一条信息边。K 小于 N，信息位度数不超过 N − K。构造种子与信道种子独立。这是通用示例，非 5G NR LDPC。',
                'en':'H = [A | B] combines seeded sparse connections and a lower bidiagonal accumulator. The first check gains an information edge if needed. K < N and degree ≤ N − K. Construction and channel seeds are independent. Generic IRA example, outside the 5G NR LDPC workflow.'})
    from .signal_chain_v1 import builtin_entries
    result.update(builtin_entries())
    from .reference_v1 import entry,ID
    result['channel',ID]=entry()
    return result


def _number(value):
    return type(value) in (float,int) and abs(value) <= 2**53-1 and math.isfinite(value)


def _field_value(field, value):
    key, kind = field['key'], field['type']
    if kind == 'boolean' and type(value) is bool:
        return value
    if kind=='text' and isinstance(value,str) and len(value)<=field.get('max_length',256) and not any(ord(c)<32 for c in value):
        return value
    if kind in ('number_array','integer_array') and isinstance(value,list) and 1<=len(value)<=field.get('max_length',256):
        item=dict(field,type=kind[:-6])
        return [_field_value(item,v) for v in value]
    if kind == 'enum' and isinstance(value,str) and value in field['choices']:
        return value
    if kind in ('integer','number') and _number(value) and field['min'] <= value <= field['max']:
        if kind == 'number':
            return float(value)
        if type(value) is int:
            return value
    raise ValueError(f'参数 {key} 类型、可选值或范围无效')


def validate_fields(fields):
    if not isinstance(fields,list) or len(fields)>32:
        raise ValueError('程序参数最多 32 项')
    seen = set()
    for field in fields:
        if not isinstance(field,dict) or set(field)-{'key','type','default','min','max','choices','label','label_en','help','help_en','max_length'}:
            raise ValueError('参数说明格式或字段不正确')
        key = field.get('key')
        if (not isinstance(key,str) or not IDENTITY.fullmatch(key) or key in seen
                or key in {'constructor','prototype','__proto__'}):
            raise ValueError('参数名不合法或重复')
        seen.add(key)
        for attr in ['label','label_en','help','help_en']:
            text = field.get(attr,key)
            if not isinstance(text,str) or len(text) > (360 if attr.startswith('help') else 80):
                raise ValueError('参数文字过长')
        kind = field.get('type')
        if kind in ('text','number_array','integer_array'):
            size=field.get('max_length',256)
            if type(size) is not int or not 1<=size<=256:raise ValueError('文本或向量长度上限为 256')
        elif 'max_length' in field:raise ValueError('该类型不支持 max_length')
        if kind in ('number','integer','number_array','integer_array'):
            if not all(_number(field.get(x)) for x in ('min','max')) or field['min'] > field['max']:
                raise ValueError(f'{key} 参数上下界无效')
            if kind in ('integer','integer_array') and any(type(field[x]) is not int for x in ('min','max')):
                raise ValueError(f'{key} 上下界必须为整数')
        elif kind=='enum':
            choices = field.get('choices')
            if (not isinstance(choices,list) or not 1<=len(choices)<=64
                    or any(not isinstance(c,str) or not 1<=len(c)<=80 for c in choices)
                    or len(choices)!=len(set(choices))):
                raise ValueError(f'{key} 枚举值无效')
        elif kind not in ('boolean','text'):
            raise ValueError('不支持的参数类型')
        _field_value(field,field.get('default'))


def parameters(program, raw):
    if not isinstance(raw,dict):
        raise ValueError('程序参数必须是 JSON 对象')
    fields = {f['key']:f for f in program['parameters']}
    if set(raw)-fields.keys():
        raise ValueError('未知参数 ' + ', '.join(sorted(set(raw)-fields.keys()))[:120])
    return {k:_field_value(field,raw.get(k,field['default'])) for k,field in fields.items()}


def _read(folder, file, limit):
    path = folder/file
    if path.resolve()!=path or not path.is_file() or path.stat().st_size>limit:
        raise ValueError(f'{file} 缺失、超过大小限制或指向其他目录')
    return path.read_bytes()


def _installed(kind, identity, version, docs=False, *, base=None, checked=True):
    key = _key(kind,identity,version)
    if (kind,identity) in builtins():
        raise ValueError('不能覆盖内置程序')
    folder = (base or directory())/key
    try:
        manifest = json.loads(_read(folder,'manifest.json',65536).decode('utf-8-sig'))
        if not isinstance(manifest,dict) or set(manifest)-{'api','kind','id','version','name','parameters','max_list_size','families','test_code','outputs','batch','interface','linear'}:
            raise ValueError('manifest.json 含未知字段')
        if (type(manifest.get('api')) is not int or manifest['api']!=1 or
                (manifest.get('kind'),manifest.get('id'),manifest.get('version'))!=(kind,identity,version)):
            raise ValueError('接口版本或目录与清单不一致')
        title = manifest.get('name')
        if not isinstance(title,str) or not 1<=len(title.strip())<=100:
            raise ValueError('程序名称长度应为 1～100')
        validate_fields(manifest.get('parameters',[]))
        from .measurements import descriptors
        descriptors(kind,manifest.get('outputs',[]))
        if 'batch' in manifest and manifest['batch']!='numpy-v1':
            raise ValueError('批接口应声明 numpy-v1')
        if 'interface' in manifest and (kind!='channel' or manifest['interface']!='iq-v1'):
            raise ValueError('仅复基带信道声明 interface = iq-v1')
        if 'linear' in manifest and (kind!='design' or type(manifest['linear']) is not bool):
            raise ValueError('linear 仅供码设计器声明线性编码')
        if (kind=='waveform' or 'interface' in manifest) and manifest.get('batch')!='numpy-v1':
            raise ValueError('波形或 I/Q 信道必须实现 numpy-v1 批接口')
        if kind in ('decoder','design'):
            families = manifest.get('families')
            if (not isinstance(families,list) or not 1<=len(families)<=32
                    or any(not isinstance(f,str) or not IDENTITY.fullmatch(f) for f in families)):
                raise ValueError('设计器和译码器需要声明支持的码族 families')
        if kind=='decoder':
            integer(manifest.get('max_list_size'),'max_list_size',1,1024)
            if type(manifest['max_list_size']) is not int:
                raise ValueError('max_list_size 应为整数')
        elif 'max_list_size' in manifest:
            raise ValueError('信道不接受 max_list_size')
        code = _read(folder,'program.py',2*1024**2)
        fingerprint = digest([manifest,sha256(code).hexdigest()])
        manifest.setdefault('parameters',[])
        manifest.update(builtin=False,sha256=fingerprint)
        if checked and _probe!=(str(directory()),key,fingerprint):
            receipt = folder/'compatibility.json'
            if not receipt.is_file():
                raise ValueError('程序未通过兼容性测试，请从安装目录执行 ImportProgram.cmd')
            test = json.loads(_read(folder,'compatibility.json',8192))
            if (not isinstance(test,dict) or test.get('protocol') not in (1,TEST_PROTOCOL) or test.get('passed') is not True
                    or test.get('program')!=key or test.get('sha256')!=fingerprint):
                raise ValueError('兼容性测试凭据与程序指纹不符，请重新导入原版')
            if test['protocol']==1 and ('outputs' in manifest or 'batch' in manifest):
                raise ValueError('扩展输出和批接口需要第二版兼容性测试')
            if test['protocol']==TEST_PROTOCOL and not isinstance(test.get('performance'),dict):
                raise ValueError('兼容性测试缺少性能记录')
            manifest['compatibility'] = test
        if docs:
            manifest['readme'] = {}
            for lang in ('zh-CN','en'):
                file = f'README.{lang}.md'
                if (folder/file).exists():
                    manifest['readme'][lang] = _read(folder,file,128*1024).decode('utf-8-sig')
        return manifest,code
    except (OSError,UnicodeError,TypeError,KeyError,RecursionError) as exc:
        raise ValueError(f'{key} 程序文件不可用，请检查本机安装') from exc


def catalog():
    from .program_registration import registration
    data = [deepcopy(x) for x in builtins().values()]
    errors = []
    for kind in KINDS:
        for path in sorted((directory()/kind).glob('*/*/manifest.json')):
            identity,version = path.parent.parent.name,path.parent.name
            try:
                manifest, _ = _installed(kind,identity,version,True)
                if not registration(_key(kind,identity,version),manifest['sha256'])['installed']:
                    continue
                manifest.pop('test_code',None)
                data.append(manifest)
            except ValueError as exc:
                errors.append(dict(program=f'{kind}/{identity}/{version}',message=str(exc)[:240]))
    data.sort(key=lambda p:(p['kind'],not p['builtin'],p['id'],tuple(-int(x) for x in p['version'].split('.'))))
    return data,errors


def _signature(folder):
    # Only reuse a verified definition while its files have identical OS
    # metadata. Worker code is keyed by the complete immutable fingerprint.
    current=[]
    try:
        for name in ('manifest.json','program.py','compatibility.json'):
            st=(folder/name).stat(follow_symlinks=False)
            current.append((st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_mode))
    except OSError as exc:
        raise ValueError('程序文件或兼容性凭据不可用，请检查本机安装') from exc
    return tuple(current)


@lru_cache(128)
def _verified(kind,identity,version,root,signature):
    spec,_=_installed(kind,identity,version)
    if str(directory())!=root or _signature(Path(root)/_key(kind,identity,version))!=signature:
        raise ValueError('读取程序期间安装发生变化')
    return spec


def resolve(kind, identity, version=None):
    if not isinstance(identity,str):
        raise ValueError('程序 ID 无效')
    program = builtins().get((kind,identity))
    if program:
        if version is not None and version!=program['version']:
            raise ValueError(f'{identity} 所选版本不可用')
        return program
    if version is None:
        raise ValueError('外部程序必须指定已安装的版本')
    key=_key(kind,identity,version)
    root=directory()
    if _probe and _probe[:2]==(str(root),key):
        return _installed(kind,identity,version)[0]
    return _verified(kind,identity,version,str(root),_signature(root/key))


def pin(program):
    return {key:program[key] for key in ('id','version','sha256')}


def custom_channel(raw, *, archived=False):
    if set(raw)-{'model','version','parameters','sampler','sampler_sha256'}:
        raise ValueError('外部信道只能设置 model、version 和 parameters')
    _key('channel',raw['model'],raw.get('version'))
    if archived:
        if (raw.get('sampler')!='plugin_v1' or not isinstance(raw.get('parameters'),dict) or
                not HASH.fullmatch(str(raw.get('sampler_sha256','')))):
            raise ValueError('信道快照无效')
        return deepcopy(raw)
    program = resolve('channel',raw['model'],raw.get('version'))
    if raw.get('sampler','plugin_v1')!='plugin_v1' or raw.get('sampler_sha256',program['sha256'])!=program['sha256']:
        raise ValueError('信道程序指纹不符，请恢复指定的程序版本')
    return dict(model=program['id'],version=program['version'],parameters=parameters(program,raw.get('parameters',{})),
                sampler='plugin_v1',sampler_sha256=program['sha256'])


def pin_config(config, raw, *, archived=False):
    """New tasks freeze both adapters. Old sampling documents stay byte-identical."""
    channel = config.get('channel') or {'model':'awgn'}
    if archived:
        return
    source = resolve('channel',channel['model'],channel.get('version'))
    decoder = resolve('decoder',config['decoder'],raw.get('decoder_version'))
    options = parameters(decoder,raw.get('decoder_parameters',{}))
    if decoder['id']!='scl_fast':
        config.update(decoder_version=decoder['version'],decoder_parameters=options,arithmetic='program_v1')
    if not source['builtin']:
        config['rng']='program_v1(seed,snr_index,chunk,frame_start,batch_size)'
    pins = dict(channel=pin(source),decoder=pin(decoder))
    wave=None
    if channel.get('sampler')=='iq_chain_v1':
        from .signal_chain_v1 import check_batch
        check_batch(config)
        w=channel['waveform']
        wave=resolve('waveform',w['model'],w['version'])
        pins['waveform']=pin(wave)
        config.update(all_zero_codeword=False,rng='iq_chain_v1(seed,snr_index,absolute_batch_start,domain)')
    elif channel.get('sampler')=='reference_llr_v1':
        from .reference_v1 import validate,RNG
        validate(config)
        config.update(all_zero_codeword=channel['parameters']['source']=='zero_word',rng=RNG)
    elif source.get('interface'):
        raise ValueError('请选择波形收发程序，或使用直接输出 LLR 的普通信道')
    if decoder['id']=='hard_bits':
        config['bit_reference']='transmitted_bits'
    if 'programs' in raw and raw['programs']!=pins:
        raise ValueError('程序版本或指纹不符，请恢复原版本')
    config['programs'] = pins
    from .measurements import bind
    bind(config,raw,source,decoder,wave)


def check_config(config):
    pins = config.get('programs')
    channel = config.get('channel') or {'model':'awgn'}
    if pins is None:
        if (config['decoder']!='scl_fast' or channel['model'] not in
                {i for (k,i),p in builtins().items() if k=='channel' and not p.get('interface')}):
            raise ValueError('外部程序缺少固定版本和指纹')
        return
    if not isinstance(pins,dict):
        raise ValueError('程序版本快照无效')
    resolved={}
    for kind,identity in [('channel',channel['model']),('decoder',config['decoder'])]:
        ref = pins.get(kind)
        if not isinstance(ref,dict):
            raise ValueError('程序指纹格式无效')
        spec=resolve(kind,identity,ref.get('version'))
        if ref!=pin(spec):
            raise ValueError(f'{identity} 程序版本或指纹不匹配，拒绝混合样本')
        resolved[kind]=spec
    if channel.get('sampler')=='iq_chain_v1':
        from .signal_chain_v1 import normalize
        normalize(channel,config['N'])
        ref=pins.get('waveform')
        w=channel['waveform']
        wave=resolve('waveform',w['model'],w['version'])
        if ref!=pin(wave) or config['all_zero_codeword'] is not False:
            raise ValueError('波形程序指纹或采样约定不匹配')
        resolved['waveform']=wave
    elif channel.get('sampler')=='reference_llr_v1':
        from .reference_v1 import normalize,validate,RNG
        validate(config)
        if (normalize(channel,config['N'])!=channel or 'waveform' in pins or config['rng']!=RNG or
                config['all_zero_codeword'] is not (channel['parameters']['source']=='zero_word')):
            raise ValueError('直接输入采样约定或版本不匹配')
    elif resolved['channel'].get('interface') or 'waveform' in pins:
        raise ValueError('I/Q 任务缺少收发快照')
    if config.get('bit_reference','payload')!=('transmitted_bits' if config['decoder']=='hard_bits' else 'payload'):
        raise ValueError('误比特统计基准与译码设置不符')
    if config.get('timing') or config.get('outputs') or any(x.get('outputs') for x in resolved.values()):
        from .measurements import bind
        expected=dict(chunk_size=config['chunk_size'],batch_size=config['batch_size'])
        bind(expected,config,resolved['channel'],resolved['decoder'],resolved.get('waveform'))
        if any(expected.get(k)!=config.get(k) for k in ('outputs','timing')):
            raise ValueError('统计量快照与程序不符')
    if config['decoder']!='scl_fast':
        decoder = resolve('decoder',config['decoder'],config.get('decoder_version'))
        if (pin(decoder)!=pins['decoder'] or config['list_size']>decoder['max_list_size'] or
                parameters(decoder,config.get('decoder_parameters',{}))!=config.get('decoder_parameters')):
            raise ValueError('译码器参数快照不匹配')
    if channel.get('sampler')=='plugin_v1' and (channel['sampler_sha256']!=pins['channel']['sha256']
            or custom_channel(channel)!=channel):
        raise ValueError('信道参数快照不匹配')


def decoder_key(config):
    if config.get('decoder','scl_fast')=='scl_fast':
        return 'scl_fast'
    return digest([config.get('decoder'),config.get('decoder_version'),config.get('decoder_parameters',{}),
                   config.get('programs',{}).get('decoder')])


def decoder_label(config):
    if config.get('decoder','scl_fast')=='scl_fast':
        return 'SCL'
    return f"{config['decoder']} v{config['decoder_version']}"


def kernel_for(config, codes):
    if config.get('decoder','scl_fast')=='scl_fast':
        from .decoder import kernel_sha256
        return kernel_sha256(codes)
    return config['programs']['decoder']['sha256']


@lru_cache(64)
def _module(kind, identity, version, expected, root):
    manifest,code = _installed(kind,identity,version)
    if manifest['sha256']!=expected or root!=str(directory()):
        raise ValueError('程序文件已经改变')
    module = types.ModuleType('polarsim_ext_'+expected)
    module.__file__ = str(directory()/_key(kind,identity,version)/'program.py')
    exec(compile(code,module.__file__,'exec',dont_inherit=True),module.__dict__)
    return module


def _entry(kind,identity,version,expected,root):
    module=_module(kind,identity,version,expected,root)
    if kind in ('design','waveform'):return module
    fn = getattr(module,'channel' if kind=='channel' else 'build_decoder',None)
    if not callable(fn):
        raise ValueError(f'{identity} 缺少 {kind} 接口函数')
    return fn


def executable(config, kind):
    ref = config['programs'][kind]
    return _entry(kind,ref['id'],ref['version'],ref['sha256'],str(directory()))


class PluginDecoder:
    def __init__(self, config, code):
        self.call = executable(config,'decoder')(deepcopy(code),config['list_size'],deepcopy(config['decoder_parameters']))
        self.payload = code['payload']
        self.outputs = config.get('outputs',{}).get('decoder',{})
        if not callable(self.call):
            raise ValueError('build_decoder 应返回可调用的译码函数')

    def statistics(self,llr,observations=None,offset=0):
        out=self.call(llr)
        if self.outputs:
            if not isinstance(out,(list,tuple)) or len(out)!=3:
                raise ValueError('已声明输出的译码器需要返回 (flags,bits,outputs)')
            if observations is not None:observations.record('decoder',offset,len(llr),out[2])
            else:
                from .measurements import validate_values
                validate_values('decoder',self.outputs,out[2],len(llr))
            out=out[:2]
        if not isinstance(out,(list,tuple)) or len(out)!=2:
            raise ValueError('译码器应返回 (错帧标志, 错比特数)')
        flags,bits = map(np.asarray,out)
        if (flags.dtype!=np.bool_ or flags.shape!=(len(llr),) or bits.shape!=flags.shape
                or bits.dtype.kind not in 'iu' or np.any(bits<0) or np.any(bits>self.payload)
                or not np.array_equal(flags,bits>0)):
            raise ValueError('译码结果的类型、帧数、错比特数或 FER 标记不一致')
        return flags,bits.astype(np.uint32,copy=False)


def channel_batches(config, code, index, chunk, absolute, observations=None):
    """Bind one deterministic source to a chunk, independent of decoder choice."""
    channel = config.get('channel')
    rho = 10**(config['snrs'][index]/10)
    seed,domain = int(config['seed']),config.get('rng_snr_index',index)
    n,k = code['N'],code['payload']
    rate = k/n
    if not channel:
        rng = np.random.default_rng(seed+domain*10**12+chunk)
        def awgn(offset, count):
            z = rng.normal(size=(count,n))
            return 2*rho*(1+z/np.sqrt(2*rate*rho))
        return awgn
    from .channels import normalize_channel
    if normalize_channel(channel,n)!=channel:
        raise ValueError('任务信道配置未规范化')
    if channel['sampler']=='iq_chain_v1':
        from .signal_chain_v1 import build_sampler
        return build_sampler(config,code,index,chunk,absolute,observations)
    if channel['sampler']=='reference_llr_v1':
        from .reference_v1 import build_sampler
        return build_sampler(config,code,index,chunk,absolute,observations)
    if channel['sampler']=='plugin_v1':
        source = executable(config,'channel')
        def draw(offset,count):
            ctx = dict(N=n,payload=k,rate=rate,ebn0_db=config['snrs'][index],rho=rho,seed=seed,
                       snr_index=domain,chunk=chunk,frame_start=absolute+offset,offset=offset,count=count)
            values=source(ctx,deepcopy(channel['parameters']))
            fields=config.get('outputs',{}).get('channel')
            if fields:
                if not isinstance(values,(list,tuple)) or len(values)!=2:
                    raise ValueError('已声明输出的信道需要返回 (llr,outputs)')
                values,outputs=values
                if observations is not None:observations.record('channel',offset,count,outputs)
                else:
                    from .measurements import validate_values
                    validate_values('channel',fields,outputs,count)
            values=np.asarray(values)
            if values.shape!=(count,n) or values.dtype!=np.float64 or not np.isfinite(values).all():
                raise ValueError(f'信道必须返回有限的 float64 数组，形状为 ({count}, {n})')
            return np.ascontiguousarray(values)
        return draw
    if channel['sampler']=='flat_coherent_iq_v2':
        from .fading_v2 import ChannelStream
        stream = ChannelStream(seed,domain,absolute)
    else:
        from .fading_v1 import FadingStream
        stream = FadingStream(seed,domain,chunk)
    return lambda offset,count: stream.llr(channel,count,n,rate,rho)


def check_codes(config, codes):
    decoder = resolve('decoder',config['decoder'],config.get('decoder_version'))
    sampler=(config.get('channel') or {}).get('sampler')
    for code in codes:
        if sampler=='reference_llr_v1' or (sampler=='iq_chain_v1' and code.get('family')=='x_uncoded'):
            from .reference_v1 import check_reference
            check_reference(config,code)
        elif sampler=='iq_chain_v1':
            from .signal_chain_v1 import check_code
            check_code(config,code)
    if config['decoder']!='hard_bits' and any(c.get('family','polar') not in decoder['families'] for c in codes):
        raise ValueError(f"{decoder['name']} 不支持当前码族，请选择与码匹配的译码器")
    if config['list_size']>decoder['max_list_size']:
        raise ValueError('L 超过译码器允许的范围')


def design_code(raw):
    from .model import normalize_code
    spec = resolve('design',raw.get('design','ldpc_ira'),raw.get('design_version'))
    if spec['id']=='polar_design':
        raise ValueError('极化码设计器不接受 LDPC 参数')
    opts = parameters(spec,raw.get('parameters',{}))
    if spec['id']=='ldpc_ira':
        from .linear_codes import generate_ira
        code = generate_ira(opts)
    else:
        module = _entry('design',spec['id'],spec['version'],spec['sha256'],str(directory()))
        if not callable(getattr(module,'design',None)):
            raise ValueError('码设计程序缺少 design(parameters) 函数')
        try:
            code = module.design(deepcopy(opts))
        except Exception as exc:
            raise ValueError('码设计程序拒绝了该参数组合：'+str(exc)[:200]) from exc
    if not isinstance(code,dict):
        raise ValueError('码设计程序须返回码定义对象')
    code = dict(code)
    from .measurements import descriptors,validate_values
    schema=descriptors('design',spec.get('outputs',[]))
    outputs=validate_values('design',schema,code.pop('outputs',{}))
    if raw.get('name'):
        code['name'] = raw['name']
    if 'description' in raw:
        code['description'] = raw['description']
    value = normalize_code(code)
    if value['family'] not in spec['families']:
        raise ValueError('程序输出码族与声明不匹配')
    metadata = value.setdefault('metadata',{})
    metadata.update(design=pin(spec),design_parameters=opts,design_hash=value['code_hash'])
    if schema:
        metadata['design_outputs']=dict(fields=schema,values={'design.'+k:v for k,v in outputs.items()})
    if not spec['builtin'] and hasattr(module,'visualize'):
        try:
            metadata['visualization'] = visualization(module.visualize(deepcopy(value)),value['N'])
        except Exception as exc:
            raise ValueError('设计程序可视化输出无效：'+str(exc)[:200]) from exc
    return value


def custom_encode(code,bits):
    ref = code.get('metadata',{}).get('design')
    if not isinstance(ref,dict):
        raise ValueError('自定义码缺少编码程序版本')
    spec = resolve('design',ref.get('id'),ref.get('version'))
    if ref!=pin(spec) or spec['builtin'] or code['family'] not in spec['families']:
        raise ValueError('自定义编码程序指纹或码族不匹配')
    module = _entry('design',ref['id'],ref['version'],ref['sha256'],str(directory()))
    if not callable(getattr(module,'encode',None)):
        raise ValueError('此设计程序未提供独立编码接口')
    result = np.asarray(module.encode(deepcopy(code),np.atleast_2d(bits)))
    if result.shape!=(len(np.atleast_2d(bits)),code['N']) or not np.all((result==0)|(result==1)):
        raise ValueError('编码输出形状或比特值无效')
    result = result.astype(np.uint8)
    return result[0] if bits.ndim==1 else result


def visualization(value,n):
    """Bounded data-only diagrams. A program never supplies executable UI content."""
    if isinstance(value,str):
        value = dict(type='html',html=value)
    if isinstance(value,dict) and value.get('type')=='html':
        from .visuals import validate_html
        html = validate_html(value.get('html'))
        return dict(type='html',html=html,**({'html_en':validate_html(value['html_en'])} if 'html_en' in value else {}))
    if not isinstance(value,dict) or value.get('type') not in ('matrix','groups'):
        raise ValueError('图形类型应为 matrix 或 groups')
    def labels(item):
        if not isinstance(item,dict) or any(not isinstance(item.get(k,''),str) or len(item.get(k,''))>120
                                             for k in ('label','label_en')):
            raise ValueError('图形标签无效')
        return {k:item[k] for k in ('label','label_en') if k in item}
    result = dict(type=value['type'], **labels(value))
    rows = value.get('rows')
    if not isinstance(rows,list) or not 1<=len(rows)<=(32 if value['type']=='groups' else 1024):
        raise ValueError('分组最多 32 个，矩阵最多 1024 行')
    result['rows'] = []
    edges = 0
    for row in rows:
        item = labels(row)
        indices = row.get('indices')
        if not isinstance(indices,list) or any(type(j) is not int or not 0<=j<n for j in indices):
            raise ValueError('图形索引须在码长范围内')
        edges += len(indices)
        if len(indices)!=len(set(indices)) or edges>65536:
            raise ValueError('图形行内索引须唯一，总点数最多 65536')
        result['rows'].append(dict(item,indices=indices))
    return result


def program_visual(spec,code,options,*,list_size=1,snr=0,statistics=None):
    """Render user-approved code only on explicit preview, outside the simulation loop."""
    kind=spec['kind']
    n=code['N']
    if spec['builtin']:
        from .visuals import builtin_diagram
        return visualization(builtin_diagram(spec,code,options,list_size,snr,statistics or {}),n)
    if kind=='design':
        visual=code.get('metadata',{}).get('visualization')
        return visualization(visual,n) if visual is not None and code.get('metadata',{}).get('design_hash')==code['code_hash'] else None
    module=_module(kind,spec['id'],spec['version'],spec['sha256'],str(directory()))
    if not hasattr(module,'visualize'):return None
    context=dict(kind=kind,program=pin(spec),code=deepcopy(code),N=n,payload=code['payload'],
                 parameters=deepcopy(options),list_size=list_size,ebn0_db=snr,statistics=deepcopy(statistics or {}))
    try:
        return visualization(module.visualize(context),n)
    except Exception as exc:
        raise ValueError('可视化输出无效：'+str(exc)[:280]) from exc
