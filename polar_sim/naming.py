"""Bounded, non-executable naming patterns and editable notes outside sampling identities."""
from datetime import datetime
import re

from .access import setting_key
from .program_routes import short_note

DEFAULTS = {
    'sequence': 'MC · {date}-{time}',
    'code': '{family} N{N} K{K} {method}{crc}',
    'task': '{code} · {snr} dB · L={L} · {channel} · {decoder}'
}
ORDER = ('date','time','family','N','K','payload','method','crc','hash','code','snr','L',
         'channel','decoder','seed','sequence','index')
KEYS = {kind:ORDER[:n] for kind,n in [('sequence',2),('code',9),('task',len(ORDER))]}
TOKEN = re.compile(r'\{([A-Za-z][A-Za-z0-9_]*)\}')


def rules(store):
    return store.setting(setting_key('naming'), {})


def format_name(kind, pattern, values=None):
    if not isinstance(pattern,str) or not 1<=len(pattern.strip())<=140 or any(ord(c)<32 for c in pattern):
        raise ValueError('命名规则为 1～140 个单行字符')
    fields=TOKEN.findall(pattern)
    if not fields or set(fields)-set(KEYS[kind]) or re.search('[{}]',TOKEN.sub('',pattern)):
        raise ValueError('命名字段无效，请使用 '+', '.join('{'+k+'}' for k in KEYS[kind]))
    now=datetime.now()
    data=dict(date=now.strftime('%Y%m%d'),time=now.strftime('%H%M%S'),family='POLAR',N=128,K=64,
              payload=64,method='ga',crc='',hash='2d18a031',code='POLAR N128 K64 ga',
              snr='2.5',L=8,channel='AWGN',decoder='SCL',seed='1024',sequence='MC',index=1)
    data.update(values or {})
    value=TOKEN.sub(lambda m:str(data.get(m[1],'')),pattern.strip())
    value=' '.join(value.split())
    if not value:raise ValueError('命名结果不能为空')
    if len(value)<=160:return value
    from .model import digest
    return value[:146].rstrip()+'… · '+digest(value)[:10]


def code_values(code):
    meta=code.get('metadata') or {}
    construction=meta.get('construction') or {}
    method=construction.get('method','') if isinstance(construction,dict) else ''
    crc=code.get('crc')
    return dict(N=code['N'],K=code['K'],payload=code['payload'],family=code['family'].upper(),
                method=method,crc=(' CRC'+str(crc['width'])) if crc else '',hash=code['code_hash'][:8])


def apply_code(store, code, raw):
    name=rules(store).get('code')
    if name and not raw.get('name'):
        code=dict(code,name=format_name('code',name,code_values(code)))
    if 'note' in raw:
        code=dict(code,metadata=dict(code.get('metadata') or {},note=short_note(raw['note'])))
    return code


def task_name(pattern, default, sequence, code, config, index):
    if not pattern and len(default)<=160:return default
    from .programs import decoder_label
    from .channels import channel_label
    return format_name('task',pattern or DEFAULTS['task'],dict(**code_values(code),
        code=code['name'],snr=f"{config['snrs'][0]:g}",L=config['list_size'],
        channel=channel_label(config.get('channel')),decoder=decoder_label(config),seed=config['seed'],
        sequence=sequence['name'],index=index+1))


def create_sequence(store,body):
    from .access import visible
    if type(body.get('auto_name',False)) is not bool:
        raise ValueError('auto_name 应为布尔值')
    with store.lock:
        name=body.get('name')
        if body.get('auto_name') and (name is None or isinstance(name,str) and not name.strip()):
            base=format_name('sequence',rules(store).get('sequence') or DEFAULTS['sequence'])
            existing={s['name'] for s in store._seqs.values() if visible(s)}
            name=base
            index=1
            while name in existing:
                index+=1
                suffix=' · '+str(index)
                name=base[:160-len(suffix)]+suffix
        return store.create_sequence(name,body.get('description',''),body.get('priority',0),body.get('note',''))


def attach(app,store):
    @app.get('/api/naming')
    def get_naming():
        return dict(rules=rules(store),defaults=DEFAULTS,fields=KEYS)

    @app.post('/api/naming')
    def save_naming(body:dict):
        patterns=body.get('rules')
        if not isinstance(patterns,dict) or set(patterns)-set(DEFAULTS):
            raise ValueError('命名规则包含未知对象')
        examples={kind:format_name(kind,patterns.get(kind) or default) for kind,default in DEFAULTS.items()}
        if any(not isinstance(v,str) for v in patterns.values()) or type(body.get('save',False)) is not bool:
            raise ValueError('规则应为字符串，save 应为布尔值')
        if body.get('save') is True:
            store.set_setting(setting_key('naming'),{k:v.strip() for k,v in patterns.items() if v})
        return dict(examples=examples,**get_naming())

    @app.post('/api/tasks/{identity}/note')
    def task_note(identity:str,body:dict):
        return store.update_task(identity,note=short_note(body.get('note')))

    @app.post('/api/codes/{identity}/note')
    def code_note(identity:str,body:dict):
        with store.lock:
            if identity not in store._codes:raise KeyError('码不存在')
            code=store._codes[identity]
            return store.save_code(dict(code,metadata=dict(code.get('metadata') or {},
                                                          note=short_note(body.get('note')))),identity)
