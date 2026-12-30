"""Discovery, presentation preferences and admission checks for program versions."""
from fastapi import Request
from fastapi.responses import FileResponse

from . import programs
from .program_registration import changes,require_registered,Uninstall
from .access import setting_key, require_admin, require_import


def program_key(program):
    return programs._key(program['kind'],program['id'],program['version'])


def require_enabled(store,kind,identity,version=None):
    spec = programs.resolve(kind,identity,version)
    key = program_key(spec)
    if not spec['builtin']:require_registered(key,spec['sha256'])
    policy = store.setting('program_policy',{}).get(key,{})
    if policy.get('enabled') is False:
        raise ValueError(f'{identity} v{spec["version"]} 已停用，不能用于新任务或新构造')
    if policy.get('sha256',spec['sha256'])!=spec['sha256']:
        raise ValueError(f'{identity} 同版本程序有变化，请换用新的版本号')
    if not spec['builtin'] and not policy:
        with store.lock:
            current = store.setting('program_policy',{})
            entry = current.setdefault(key,dict(enabled=True,sha256=spec['sha256']))
            if not entry['enabled'] or entry['sha256']!=spec['sha256']:
                raise ValueError('程序已停用或版本已变化')
            store.set_setting('program_policy',current)
    return spec


def check_signal_refs(store,codes,config,channels):
    # Reject retired waveform layouts and external encoders before calling them.
    waves=[config.get('waveform')]+[c.get('waveform') for c in channels if isinstance(c,dict)]
    encoded=any(isinstance(c,dict) and c.get('model')=='llr-input' and
                (not isinstance(c.get('parameters'),dict) or c['parameters'].get('source')!='zero_word')
                for c in channels)
    for wave in waves:
        if not isinstance(wave,dict):continue
        require_enabled(store,'waveform',wave.get('model'),wave.get('version'))
        encoded=True
    if encoded:
        for code in codes:
            if code['family'].startswith('x_') and code['family']!='x_uncoded':
                ref=code.get('metadata',{}).get('design',{})
                spec=require_enabled(store,'design',ref.get('id'),ref.get('version'))
                if ref!=programs.pin(spec):raise ValueError('外部编码器指纹不匹配')


def check_admission(store,configs):
    policy = store.setting('program_policy',{})
    seen=set()
    for config in configs:
        for kind,ref in config['programs'].items():
            key = programs._key(kind,ref['id'],ref['version'])
            if (key,ref['sha256']) in seen:continue
            seen.add((key,ref['sha256']))
            if (kind,ref['id']) not in programs.builtins():
                if programs.pin(require_enabled(store,kind,ref['id'],ref['version']))!=ref:
                    raise ValueError('程序在任务校验期间已变化')
                policy = store.setting('program_policy',{})
            item = policy.get(key,{})
            if not item.get('enabled',True) or item.get('sha256',ref['sha256'])!=ref['sha256']:
                raise ValueError(f'{ref["id"]} v{ref["version"]} 已停用或版本内容有变化，不能新建任务')


def short_note(value):
    if not isinstance(value,str) or len(value)>100 or any(ord(c)<32 for c in value):
        raise ValueError('短备注最多 100 字符，请使用单行文本')
    return value.strip()


def listing(store):
    items,errors = programs.catalog()
    policy = store.setting('program_policy',{})
    preferences = store.setting(setting_key('program_preferences'),{})
    for program in items:
        key = program_key(program)
        entry = policy.get(key,{})
        changed = entry.get('sha256',program['sha256'])!=program['sha256']
        item = preferences.get(key,{})
        program.update(key=key,enabled=entry.get('enabled',True) and not changed,changed=changed,
                       note=item.get('note',''),favorite=item.get('favorite',False))
    return dict(items=items,errors=errors,contract=1)

def attach(app,store):
    from .web import STATIC

    from .visuals import attach as attach_visuals
    attach_visuals(app)

    @app.post('/api/programs/import')
    async def import_package(request:Request,previous_key:str|None=None,previous_sha256:str|None=None):
        require_import()
        from .program_import import stage_upload, MAX_PACKAGE
        from starlette.concurrency import run_in_threadpool
        data=bytearray()
        async for block in request.stream():
            if len(data)+len(block)>MAX_PACKAGE:
                raise ValueError('程序包上限为 3 MiB')
            data.extend(block)
        return await run_in_threadpool(stage_upload,store,bytes(data),previous_key,previous_sha256)

    uninstall=Uninstall()

    @app.post('/api/programs/uninstall/preview')
    def preview_uninstall(request:Request,body:dict):
        require_import()
        with store.lock:
            return uninstall.preview(body,request.state.session['csrf'])

    @app.post('/api/programs/uninstall')
    def confirm_uninstall(request:Request,body:dict):
        require_import()
        with store.lock,changes(programs.directory()):
            return uninstall.confirm(body,request.state.session['csrf'])

    @app.get('/programs',include_in_schema=False)
    def programs_page():
        return FileResponse(STATIC/'index.html',media_type='text/html')

    @app.get('/api/programs/contract')
    def contract(lang:str='zh-CN'):
        return FileResponse(STATIC/('programs.en.html' if lang=='en' else 'programs.html'),media_type='text/html')

    @app.get('/api/programs')
    def list_programs():
        return listing(store)

    def selected(body):
        kind = body.get('kind')
        if kind not in programs.KINDS:
            raise ValueError('请选择程序类型')
        program = programs.resolve(kind,body.get('id'),body.get('version'))
        if body.get('sha256')!=program['sha256']:
            raise ValueError('程序版本已改变，请重新扫描')
        key=program_key(program)
        if not program['builtin']:require_registered(key,program['sha256'])
        return key

    @app.post('/api/programs/preference')
    def preference(body:dict):
        key = selected(body)
        if type(body.get('favorite')) is not bool:
            raise ValueError('收藏状态必须为布尔值')
        value = dict(note=short_note(body.get('note','')),favorite=body['favorite'])
        with store.lock:
            prefs = store.setting(setting_key('program_preferences'),{})
            prefs[key] = value
            store.set_setting(setting_key('program_preferences'),prefs)
        return value

    @app.post('/api/programs/availability')
    def availability(body:dict):
        require_admin()
        key = selected(body)
        if type(body.get('enabled')) is not bool:
            raise ValueError('启用状态必须为布尔值')
        with store.lock:
            policy = store.setting('program_policy',{})
            if key in policy and policy[key]['sha256']!=body['sha256']:
                raise ValueError('相同版本号的程序内容已改变，请使用新的版本号')
            policy[key] = dict(enabled=body['enabled'],sha256=body['sha256'])
            store.set_setting('program_policy',policy)
        return policy[key]
