"""Authenticated local/LAN API. No CDN, external database or front-end runtime."""
from contextlib import asynccontextmanager
import hashlib
import csv
import io
import math
import hmac
import json
import os
import re
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import urlparse, quote
import uuid
import zipfile

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

import psutil

from . import __version__
from .decoder import DECODER_REGISTRY, kernel_sha256
from .engine import Engine
from .model import integer
from .model import normalize_code
from .generator import generate
from .plot_export import export_code as export_plot_code
from .store import Store, atomic_json, file_sha
from .channels import channel_key,channel_label,channel_metadata
from .temporal_stats import CI_FIELDS
from .programs import decoder_key, decoder_label

STATIC = Path(__file__).resolve().parent/'static'


def export_filename(name,identity,extension,tag=''):
    label=re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')[:60].rstrip(' .') or '仿真序列'
    stamp=identity.rsplit('_',1)[-1]
    return f'{label}_{stamp}{"_"+tag if tag else ""}.{extension}'


def attachment(filename):
    return {'Content-Disposition':f"attachment; filename=\"polar-export.{filename.rsplit('.',1)[-1]}\"; filename*=UTF-8''"+quote(filename,safe='')}


from .accounts import Auth, permitted
from . import api_tokens,agent_routes
from .access import principal, visible, current_id, owner


def create_app(data_dir, start_engine=True):
    store = Store(data_dir)
    engine = Engine(store)
    auth = Auth(store)
    kernel_id = kernel_sha256()
    from .live_view import LiveView
    live = LiveView(store, engine)
    intents, exports_in_progress = {}, {}

    @asynccontextmanager
    async def lifespan(app):
        if start_engine:
            engine.start()
        yield
        await run_in_threadpool(app.state.clear_uploads)
        await run_in_threadpool(app.state.archive_jobs.close)
        await run_in_threadpool(app.state.compact_jobs.close)
        if hasattr(app.state, 'backup_jobs'):
            await run_in_threadpool(app.state.backup_jobs.close)
        if start_engine:
            await run_in_threadpool(engine.stop)

    app = FastAPI(title='Polar 仿真管理器', version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.engine, app.state.auth = store, engine, auth

    @app.middleware('http')
    async def protect(request, call_next):
        if request.url.path.startswith('/api/'):
            public = request.url.path in ('/api/health', '/api/auth/status', '/api/auth/setup', '/api/auth/login', '/api/auth/register')
            if request.method not in ('GET', 'HEAD'):
                origin = request.headers.get('origin')
                if origin and urlparse(origin).netloc != request.headers.get('host'):
                    return JSONResponse({'error':'跨站请求被拒绝'}, status_code=403)
                if request.url.path not in ('/api/backups/restore','/api/updates/upload') and int(request.headers.get('content-length', 0)) > 8*1024*1024:
                    return JSONResponse({'error':'JSON 导入体积上限为 8 MiB'}, status_code=413)
            authorization=request.headers.get('authorization')
            if authorization is not None:
                scheme,_,raw=authorization.partition(' ')
                session=api_tokens.authenticate(store._settings,raw) if scheme.lower()=='bearer' else None
                if not session:
                    return JSONResponse({'error':'Invalid or expired PolarSim API token'},status_code=401)
                if request.url.path!='/api/health' and not api_tokens.permitted(session,request.method,request.url.path):
                    return JSONResponse({'error':'Endpoint outside API token scope'},status_code=403)
            else:
                session = auth.session(request)
            if request.url.path=='/api/local/stop' and request.client.host in ('127.0.0.1','::1') and getattr(app.state,'local_token',None) and hmac.compare_digest(request.headers.get('x-local-token',''),app.state.local_token):public=True
            if not public and not session:
                return JSONResponse({'error':'请先登录'}, status_code=401)
            if not public and authorization is None and request.method not in ('GET', 'HEAD'):
                if not hmac.compare_digest(request.headers.get('x-csrf-token', ''), session['csrf']):
                    return JSONResponse({'error':'请求校验失败，请重新登录'}, status_code=403)
            if request.method not in ('GET','HEAD') and request.url.path not in ('/api/backups/restore','/api/local/stop','/api/updates/upload','/api/programs/import'):
                try:body=await request.json()
                except ValueError:return JSONResponse({'error':'请求体应为有效 JSON 对象'},status_code=400)
                if not isinstance(body,dict):return JSONResponse({'error':'请求体应为 JSON 对象'},status_code=400)
            if not public and not permitted(session['user'],request.method,request.url.path.rstrip('/')):
                return JSONResponse({'error':'当前用户组没有执行此操作的权限'},status_code=403)
            request.state.session=session
        session = getattr(request.state,'session',None)
        scope = principal.set(session['user'] if session else None)
        try:
            response = await call_next(request)
        finally:
            principal.reset(scope)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers.setdefault('X-Frame-Options','DENY')
        response.headers['Cache-Control'] = 'no-store'
        response.headers.setdefault('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exception):
        return JSONResponse({'error':str(exception)}, status_code=400)

    @app.exception_handler(KeyError)
    async def missing(request, exception):
        return JSONResponse({'error':str(exception)}, status_code=404)

    @app.exception_handler(PermissionError)
    async def denied(request, exception):
        return JSONResponse({'error':str(exception)}, status_code=403)

    @app.get('/sequences',include_in_schema=False)
    @app.get('/codes',include_in_schema=False)
    @app.get('/resources',include_in_schema=False)
    @app.get('/generator',include_in_schema=False)
    @app.get('/editor',include_in_schema=False)
    @app.get('/plots',include_in_schema=False)
    @app.get('/')
    def index():
        return FileResponse(STATIC/'index.html')

    @app.get('/sequences/{identity}/logs',include_in_schema=False)
    @app.get('/sequences/{identity}',include_in_schema=False)
    def sequence_page(identity:str):
        store._id(identity)
        return FileResponse(STATIC/'index.html')

    @app.get('/app.js')
    def script():
        return FileResponse(STATIC/'app.js', media_type='application/javascript')

    @app.get('/workspace.js',include_in_schema=False)
    def workspace_script():
        return FileResponse(STATIC/'workspace.js',media_type='application/javascript')

    @app.get('/plotting.js',include_in_schema=False)
    def plotting_script():
        return FileResponse(STATIC/'plotting.js',media_type='application/javascript')

    @app.get('/features-v110.js',include_in_schema=False)
    def feature_script():return FileResponse(STATIC/'features-v110.js',media_type='application/javascript')

    @app.get('/diagnostics-v120.js',include_in_schema=False)
    def diagnostics_script():return FileResponse(STATIC/'diagnostics-v120.js',media_type='application/javascript')

    @app.get('/startup-v121.js',include_in_schema=False)
    def startup_script():return FileResponse(STATIC/'startup-v121.js',media_type='application/javascript')

    @app.get('/channels-v130.js',include_in_schema=False)
    def channels_script():return FileResponse(STATIC/'channels-v130.js',media_type='application/javascript')

    @app.get('/live-v150.js',include_in_schema=False)
    def live_script():return FileResponse(STATIC/'live-v150.js',media_type='application/javascript')

    @app.get('/sched-v150.js',include_in_schema=False)
    def scheduler_script():return FileResponse(STATIC/'sched-v150.js',media_type='application/javascript')

    @app.get('/compact-v160.js',include_in_schema=False)
    def compact_script():return FileResponse(STATIC/'compact-v160.js',media_type='application/javascript')

    # Register only the packaged presentation assets, including before sign-in.
    def register_asset(filename, media_type):
        def serve():
            return FileResponse(STATIC / filename, media_type=media_type)
        app.add_api_route('/'+filename, serve, methods=['GET'], include_in_schema=False)

    for name in ('theme', 'overview', 'workpages', 'design', 'monitor', 'programs', 'archives', 'accounts', 'library', 'statistics', 'comparisons', 'signals', 'templates', 'tokens'):
        register_asset(name+'.css', 'text/css')
    for name in ('shell', 'overview', 'workpages', 'locale', 'interface', 'design', 'monitor', 'programs', 'archives', 'accounts', 'library', 'statistics', 'comparisons', 'signals', 'templates', 'tokens'):
        register_asset(name+'.js', 'application/javascript')
    register_asset('guide.js','application/javascript')
    register_asset('metric_plot.js','application/javascript')
    register_asset('polarsim.svg', 'image/svg+xml')

    @app.get('/api/verification')
    def verification_status():
        if principal.get()['admin']:return store.verification.snapshot()
        return dict(status='idle',mode=None,origin=None,tasks_total=0,tasks_done=0,chunks_total=0,chunks_done=0,
            reused=0,metadata_read=0,archives_checked=0,current_task=None,current_name=None,errors=[],started_at=None,finished_at=None)

    @app.post('/api/verification/start')
    async def verification_start(request:Request):
        return await run_in_threadpool(engine.verify_all,(await request.json()).get('mode','full'))

    @app.post('/api/codes/from-matrix')
    def from_matrix(body:dict):
        return normalize_code(dict(precoding_matrix=body.get('matrix'),name=body.get('name','矩阵构造码'),
            systematic=body.get('systematic',False),bit_reversal=body.get('bit_reversal',False),crc=body.get('crc')))

    @app.post('/api/codes/encode')
    def encode_code(body:dict):
        from .matrix_code import encode_message
        code=normalize_code(body.get('code'))
        return dict(codeword=encode_message(code,body.get('message')).tolist(),systematic_positions=code.get('systematic_positions'),
                    input_convention='K bits including appended CRC',bit_reversal=code['bit_reversal'])

    @app.get('/doc-theme.css',include_in_schema=False)
    @app.get('/api/doc-theme.css',include_in_schema=False)
    def documentation_theme():
        return FileResponse(STATIC/'doc-theme.css', media_type='text/css')

    @app.get('/style.css')
    @app.get('/api/style.css',include_in_schema=False)
    def style():
        return FileResponse(STATIC/'style.css', media_type='text/css')

    @app.get('/api/health')
    def health():
        return dict(app='polar-simulation-manager', version=__version__, pid=os.getpid(), initialized=auth.initialized)

    @app.get('/api/auth/status')
    def auth_status(request: Request):
        session = auth.session(request)
        return dict(**auth.public(),authenticated=bool(session),csrf=session['csrf'] if session else None,
                    user=session['user'] if session else None)

    @app.post('/api/auth/setup')
    async def setup(request: Request):
        body = await request.json()
        await run_in_threadpool(auth.setup,body.get('token'),body.get('password'),body.get('email'))
        return dict(ok=True)

    @app.post('/api/auth/login')
    async def login(request: Request):
        body = await request.json()
        token, csrf = await run_in_threadpool(auth.login,body.get('password', ''), request.client.host if request.client else 'unknown',body.get('email'))
        response = JSONResponse(dict(csrf=csrf,user_id=auth.sessions[token]['user_id']))
        response.set_cookie('polar_session', token, httponly=True, samesite='strict',
                            secure=request.url.scheme == 'https', max_age=24*3600)
        return response

    @app.post('/api/auth/logout')
    def logout(request: Request):
        with auth.session_lock:
            auth.sessions.pop(request.cookies.get('polar_session'), None)
        response = JSONResponse(dict(ok=True))
        response.delete_cookie('polar_session')
        return response

    @app.get('/api/system')
    def system():
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(os.fspath(store.root))
        user=principal.get()
        runtime=engine.snapshot(include_points=False)
        activity=None
        with store.lock:
            running=[r for r in store._rows.values() if r['status']=='running' or r['id'] in runtime.get('assignments',{})]
            if auth.state['show_activity']:
                activity=dict(users=len({owner(store._seqs[r['sequence_id']]) for r in running}),tasks=len(running))
            if not user['admin']:
                assignments={key:v for key,v in runtime.get('assignments',{}).items() if store.can_read_task(key)}
                runtime.update(assignments=assignments,pending=sum(assignments.values()),error=None,verification=verification_status())
        return dict(hardware=engine.info,runtime=runtime,user=user,activity=activity,
            memory_available=memory.available,memory_used_percent=memory.percent,
            cpu_percent=engine.cpu_percent,cpu_per_core=engine.cpu_per_core,disk_free=disk.free,
            kernel_sha256=kernel_id,data_directory=str(store.root) if user['admin'] else '',
            decoders=DECODER_REGISTRY,filesystem=store.filesystem_status(refresh=False) if user['admin'] else dict(errors=[]),
            log_error=store.log_error if user['admin'] else None)

    @app.post('/api/resources')
    async def resources(request: Request):
        return await run_in_threadpool(engine.set_resources,await request.json())

    @app.get('/api/codes')
    def codes():
        return store.codes()

    @app.post('/api/codes/normalize')
    def normalize(body:dict):
        return normalize_code(body.get('json',body.get('code')),body.get('name'))

    @app.post('/api/codes/generate')
    async def generate_code(request:Request):
        body=await request.json()
        from .program_routes import require_enabled
        await run_in_threadpool(require_enabled,store,'design',body.get('design','ldpc_ira' if body.get('family')=='ldpc' else 'polar_design'),body.get('design_version'))
        code=await run_in_threadpool(generate,body)
        code=await run_in_threadpool(naming.apply_code,store,code,body)
        if type(body.get('save',False)) is not bool:raise ValueError('save 应为布尔值')
        if body.get('save',False):await run_in_threadpool(store.import_codes,code)
        return code

    @app.get('/api/code-schema')
    @app.get('/api/code.schema.json',include_in_schema=False)
    def code_schema():
        return FileResponse(STATIC/'code.schema.json',media_type='application/schema+json')

    @app.get('/api/guide-index.js',include_in_schema=False)
    def guide_index():
        return FileResponse(STATIC/'guide-index.js',media_type='application/javascript')

    @app.get('/api/guide-index.en.js',include_in_schema=False)
    def guide_index_en():
        return FileResponse(STATIC/'guide-index.en.js',media_type='application/javascript')

    @app.get('/api/docs')
    def api_docs(lang: str = 'zh-CN'):
        return FileResponse(STATIC/('api.en.html' if lang == 'en' else 'api.html'))

    @app.get('/api/signals/contract')
    def signal_docs(lang: str = 'zh-CN'):
        return FileResponse(STATIC/('waveforms.en.html' if lang=='en' else 'waveforms.html'))

    @app.get('/help')
    def help_page(lang: str = 'zh-CN'):
        return FileResponse(STATIC/('help.en.html' if lang == 'en' else 'help.html'))

    @app.post('/api/codes/save')
    def save_code(body:dict):
        return store.save_code(body.get('json',body.get('code')),body.get('original_id'))

    @app.post('/api/files/reload')
    def reload_files():
        with engine.lock:return store.reload(True)

    @app.get('/api/openapi.json')
    def openapi():
        return app.openapi()

    def sequence_view(identity,full=True):
        with engine.lock:
            sequence=store.get_sequence(identity)
            if isinstance(sequence.get('metrics'),list):sequence['selected_metrics']=sequence['metrics']
            sequence['metrics']=engine.sequence_metrics(sequence)
            for task in sequence['tasks']:task.pop('document',None)
            if not full:sequence.pop('tasks',None)
            return sequence

    @app.get('/api/sequences')
    def sequences():
        return live.read(force=True)

    @app.get('/api/live/sequences')
    def live_sequences():
        return live.read()

    @app.get('/api/live/sequences/{identity}')
    def live_sequence(identity:str,since:int=-1):
        return live.read(identity,since)

    @app.get('/api/pairing/tasks')
    def pairing_tasks(q:str='',seed:str='',baseline:str='',compatible:bool=False,offset:int=0,limit:int|None=None):
        from .seed_library import find_tasks
        return find_tasks(store,q,seed,baseline,compatible,offset,limit)

    @app.get('/api/pairing/compare')
    def pairing_compare(a:str,b:str):
        from .pairing import compare
        from .compact_jobs import check_read
        with store.lock:
            left,right=store.get_task(a),store.get_task(b)
            protected={a,b,left['sequence_id'],right['sequence_id']}
            check_read(store,protected)
            for key in protected:exports_in_progress[key]=exports_in_progress.get(key,0)+1
        try:
            return compare(store,left,right)
        finally:
            with store.lock:
                for key in protected:
                    exports_in_progress[key]-=1
                    if not exports_in_progress[key]:del exports_in_progress[key]

    @app.post('/api/sequences')
    async def create_sequence(request:Request):
        body=await request.json()
        return await run_in_threadpool(naming.create_sequence,store,body)

    @app.get('/api/sequences/{identity}')
    def sequence(identity:str):
        return sequence_view(identity)

    @app.post('/api/sequences/{identity}/tasks/batch')
    async def batch_tasks(identity:str,request:Request):
        body=await request.json()
        return await run_in_threadpool(store.create_batch,identity,body.get('code_ids'),body.get('list_sizes'),body.get('config',{}),body.get('priority',0),body.get('scheduled',0),body.get('start',True),body.get('overrides'),channels=body.get('channels'),baseline_task_id=body.get('baseline_task_id'),note=body.get('note',''))

    @app.post('/api/sequences/{identity}/tasks/preview')
    async def preview_tasks(identity:str,request:Request):
        body=await request.json()
        return await run_in_threadpool(store.create_batch,identity,body.get('code_ids'),body.get('list_sizes'),body.get('config',{}),body.get('priority',0),body.get('scheduled',0),body.get('start',True),body.get('overrides'),preview=True,channels=body.get('channels'),baseline_task_id=body.get('baseline_task_id'),note=body.get('note',''))

    @app.get('/api/crc-suggestions')
    def crc_suggestions(width:int=8):
        from .crc_catalog import suggestions
        return suggestions(width)

    @app.post('/api/sequences/{identity}/pause')
    def pause_sequence(identity:str):return engine.pause_sequence(identity)

    @app.post('/api/sequences/{identity}/resume')
    def resume_sequence(identity:str):return engine.resume_sequence(identity)

    @app.post('/api/sequences/{identity}/budget')
    async def sequence_budget(identity:str,request:Request):
        return await run_in_threadpool(engine.update_budgets,identity,await request.json(),sequence=True)

    @app.post('/api/sequences/{identity}/update')
    def update_sequence(identity:str,body:dict):
        with engine.lock,store.lock:
            sequence=store.get_sequence(identity)
            name=body.get('name',sequence['name'])
            description=body.get('description',sequence['description'])
            if not isinstance(name,str) or not 1<=len(name.strip())<=160:raise ValueError('名称长度应为 1～160')
            if not isinstance(description,str) or len(description)>4000:raise ValueError('描述过长')
            priority=integer(body.get('priority',sequence['priority']),'序列优先级',0,100)
            store.update_sequence(identity,name=name.strip(),description=description,priority=priority,
                                  note=naming.short_note(body.get('note',sequence.get('note',''))))
            store.event(identity,'sequence_edited',f'序列设置已更新：名称 {name.strip()}，优先级 {priority}')
        return sequence_view(identity)

    @app.get('/api/sequences/{identity}/csv')
    def sequence_csv(identity:str):
        sequence=store.get_sequence(identity,False)
        folder=store.publish_sequence(identity)
        return FileResponse(folder/('fer-v'+__version__+'.csv'),filename=export_filename(sequence['name'],identity,'csv'),media_type='text/csv')

    def json_bytes(value):
        return (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode('utf-8')

    def pack_export(identity,scope,snapshots,files,leases,filename):
        # Metadata is snapshotted and chunks pinned before the caller releases its lock.
        path=store.root/'exports'/(store.new_id('export')+'.zip')
        try:
            manifest=[]
            with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_STORED,allowZip64=True) as archive:
                for name,value in snapshots.items():
                    archive.writestr(name,value);manifest.append(dict(path=name,sha256=hashlib.sha256(value).hexdigest()))
                for task_id,first,end,prefix in files:
                    for i in range(first,end):
                        record=store.chunk_record(task_id,i)
                        metadata=record.metadata_bytes()
                        for ext,data in [('json',metadata),('npz',record.archive_bytes(json.loads(metadata)))]:
                            name=f'{prefix}{task_id}_{i:08d}.{ext}'
                            archive.writestr(name,data);manifest.append(dict(path=name,sha256=hashlib.sha256(data).hexdigest()))
                archive.writestr('export_manifest.json',json.dumps(dict(schema_version=1,id=identity,scope=scope,files=manifest),ensure_ascii=False,indent=2))
        except Exception:
            path.unlink(missing_ok=True);raise
        finally:
            with store.lock:
                for key in leases:
                    exports_in_progress[key]-=1
                    if not exports_in_progress[key]:del exports_in_progress[key]
        return FileResponse(path,filename=filename,background=BackgroundTask(path.unlink,missing_ok=True))

    @app.get('/api/sequences/{identity}/export')
    def sequence_export(identity:str,scope:str='results'):
        if scope not in ('results','all'):raise ValueError('scope 应为 results 或 all')
        with store.lock:
            if scope=='all':
                from .compact_jobs import check_read
                check_read(store,[identity])
            sequence=store.get_sequence(identity)
            folder=store.publish_sequence(identity)
            snapshots={'sequence.json':(folder/'sequence.json').read_bytes(),'fer.csv':store.csv_bytes(sequence['tasks'],identity),
                       'statistics.csv':results.export(sequence['tasks'])}
            files=[];groups={}
            for task in sequence['tasks']:groups.setdefault(store.task_dir(task['id']),[]).append(task)
            for group,jobs in groups.items():
                store.publish(jobs[0]['id'])
                prefix=group.name+'/'
                snapshots[prefix+'code.json']=json_bytes(jobs[0]['codes'][0])
                snapshots[prefix+'tasks.json']=json_bytes(dict(schema_version=1,code_hash=jobs[0]['codes'][0]['code_hash'],tasks=[store.serialize_row(store._rows[t['id']]) for t in jobs]))
                snapshots[prefix+'fer.csv']=store.csv_bytes(jobs,identity)
                if scope=='all':
                    for task in jobs:
                        if task['chunks_deleted']:raise ValueError('有任务已删除 chunks，请选择结果汇总导出')
                        for p in task['points']:
                            files.append((task['id'],0,p['next_chunk'],prefix+'chunks/'))
            leases=[identity]+[t['id'] for t in sequence['tasks']]
            for key in leases:exports_in_progress[key]=exports_in_progress.get(key,0)+1
        return pack_export(identity,scope,snapshots,files,leases,export_filename(sequence['name'],identity,'zip',scope))


    @app.post('/api/codes')
    def import_codes(body:dict):
        raw=body.get('json',body.get('code'))
        if 'description' in body:
            if isinstance(raw,str):raw=json.loads(raw.lstrip('\ufeff'))
            if isinstance(raw,dict):raw=dict(raw,description=body['description'])
        return store.import_codes(raw,body.get('name'))

    @app.get('/api/codes/{identity}/export')
    def export_code(identity: str):
        known = {c['code_hash']: c for c in store.codes()}
        if identity not in known:
            raise KeyError('码不存在')
        from fastapi.responses import Response
        return Response(json.dumps(known[identity], ensure_ascii=False, indent=2)+'\n', media_type='application/json',
            headers={'Content-Disposition':f'attachment; filename="{identity[:16]}.json"'})

    @app.get('/api/tasks')
    def tasks():
        return [{k: v for k, v in t.items() if k not in ('document','codes','points')} | dict(points_count=len(t['points'])) for t in store.tasks()]

    @app.post('/api/tasks')
    def create_task(body:dict):
        name=body.get('name')
        if name is not None and (not isinstance(name,str) or not 1<=len(name.strip())<=160):raise ValueError('任务名称长度应为 1～160')
        if not isinstance(body.get('config',{}),dict):raise ValueError('config 应为 JSON 对象')
        if not body.get('sequence_id') or not body.get('code_id') or body.get('snr') is None:raise ValueError('需要 sequence_id、code_id 和 snr')
        with engine.lock:
            task=store.create_batch(body.get('sequence_id'),[body.get('code_id')],[body.get('list_size',32)],
                dict(body.get('config',{}),snrs=[body.get('snr')]),body.get('priority',0),body.get('scheduled',0),body.get('start',True),baseline_task_id=body.get('baseline_task_id'),note=body.get('note',''))[0]
            if name is not None:
                store.update_task(task['id'],name=name.strip())
                task=store.get_task(task['id'])
            return task

    @app.get('/api/tasks/{task_id}')
    def task(task_id: str):
        return store.get_task(task_id)

    @app.post('/api/tasks/{task_id}/pause')
    def pause(task_id: str):
        return engine.pause(task_id)

    @app.post('/api/tasks/{task_id}/resume')
    def resume(task_id: str):
        return engine.resume(task_id)

    @app.post('/api/tasks/{task_id}/budget')
    async def task_budget(task_id:str,request:Request):
        return await run_in_threadpool(engine.update_budgets,task_id,await request.json())

    @app.post('/api/tasks/{task_id}/priority')
    def priority(task_id:str,body:dict):
        value = integer(body.get('priority'), '优先级', 0, 100)
        store.update_task(task_id,priority=value)
        return dict(ok=True)

    @app.get('/api/tasks/{task_id}/chunks')
    def chunks(task_id: str, code_hash: str, snr_index: int, offset: int=0, limit: int=100):
        task = store.get_task(task_id)
        if (code_hash, snr_index) not in {(p['code_hash'], p['snr_index']) for p in task['points']}:
            raise ValueError('未知码/SNR 点')
        point = next(p for p in task['points'] if (p['code_hash'],p['snr_index']) == (code_hash,snr_index))
        offset, limit = integer(offset, 'offset', 0), integer(limit, 'limit', 1, 200)
        data = []
        if not task['chunks_deleted']:
            from .compact_jobs import check_read
            with store.lock:
                check_read(store,[task_id])
                exports_in_progress[task_id]=exports_in_progress.get(task_id,0)+1
            try:
                for i in range(offset, min(point['next_chunk'], offset+limit)):
                    data.append(store.chunk_record(task_id,i).metadata())
            finally:
                with store.lock:
                    exports_in_progress[task_id]-=1
                    if not exports_in_progress[task_id]:del exports_in_progress[task_id]
        return dict(total=point['next_chunk'], items=data, chunks_deleted=bool(task['chunks_deleted']))

    @app.get('/api/tasks/{task_id}/csv')
    def csv_result(task_id: str):
        return Response(store.csv_bytes([store.get_task(task_id)]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="fer.csv"'})

    @app.get('/api/tasks/{task_id}/scl-errors.csv')
    def scl_error_records(task_id:str):
        path=store.root/'exports'/(store.new_id('scl_errors')+'.csv')
        with store.lock:
            from .compact_jobs import check_read
            check_read(store,[task_id])
            task=store.get_task(task_id)
            if task['chunks_deleted']:raise ValueError('chunks 已删除，逐帧 SCL 记录不可用；累计统计仍保留')
            markers=(store.chunk_record(task_id,i) for p in task['points'] for i in range(p['next_chunk']))
            exports_in_progress[task_id]=exports_in_progress.get(task_id,0)+1
        try:
            with path.open('wb') as stream:
                for block in store.scl_error_csv(task,markers):stream.write(block)
        except Exception:
            path.unlink(missing_ok=True);raise
        finally:
            with store.lock:
                exports_in_progress[task_id]-=1
                if not exports_in_progress[task_id]:del exports_in_progress[task_id]
        return FileResponse(path,media_type='text/csv',headers=attachment(export_filename(task['name'],task_id,'csv','scl_errors')),
                            background=BackgroundTask(path.unlink,missing_ok=True))


    @app.get('/api/tasks/{task_id}/export')
    def export(task_id: str, scope: str='results', code_hash: str='', snr_index: int=-1, first: int=0, last: int=2**63-1):
        if scope not in ('results','chunks','all') or first<0 or last<first:raise ValueError('导出范围无效')
        with store.lock:
            task=store.get_task(task_id)
            snapshots={'code.json':json_bytes(task['codes'][0]),'task.json':json_bytes(store.serialize_row(store._rows[task_id])),'fer.csv':store.csv_bytes([task])}
            files=[]
            if scope in ('chunks','all'):
                from .compact_jobs import check_read
                check_read(store,[task_id])
                if task['chunks_deleted']:raise ValueError('chunks 已删除')
                for point in task['points']:
                    if code_hash and point['code_hash']!=code_hash:continue
                    if snr_index>=0 and point['snr_index']!=snr_index:continue
                    files.append((task_id,first,min(point['next_chunk'],last+1),'chunks/'))
            leases=[task_id,task['sequence_id']]
            for key in leases:exports_in_progress[key]=exports_in_progress.get(key,0)+1
        return pack_export(task_id,scope,snapshots,files,leases,export_filename(task['name'],task_id,'zip',scope))


    @app.get('/api/events')
    def events(sequence_id:str='',task_id:str='',cursor:int|None=None,limit:int=25,level:str='',category:str='',q:str=''):
        return store.events(sequence_id or None,cursor=cursor,limit=limit,level=level,category=category,query=q,task_id=task_id)

    @app.get('/api/sequences/{identity}/events')
    def sequence_events(identity:str,cursor:int|None=None,limit:int=25,level:str='',category:str='',q:str=''):
        return store.events(identity,cursor=cursor,limit=limit,level=level,category=category,query=q)

    @app.get('/api/seeds')
    def seeds(q:str='',offset:int=0,limit:int=25,starred:bool=False,order:str='recent'):
        return store.seeds(q,offset,limit,starred,order)

    @app.post('/api/seeds/{seed}/preference')
    def edit_seed(seed:str,body:dict):
        from .seed_library import annotate
        return annotate(store,seed,body)

    @app.post('/api/seeds/generate')
    async def seed_generate(request:Request):
        body=await request.json();mode=body.get('mode','random')
        if mode not in ('random','time'):raise ValueError('种子生成方式应为 random 或 time')
        value=secrets.randbits(63) if mode=='random' else time.time_ns()%(2**63)
        return dict(seed=str(value),mode=mode)

    @app.post('/api/sequences/{identity}/export-selected')
    def export_selected(identity:str,body:dict):
        kind=body.get('format','csv')
        if kind not in ('csv','zip'):raise ValueError('format 应为 csv 或 zip')
        with store.lock:jobs=store.selected_tasks(identity,body.get('task_ids'))
        content=store.csv_bytes(jobs,identity)
        sequence=store.get_sequence(identity,False)
        if kind=='csv':return Response(content,media_type='text/csv',headers=attachment(export_filename(sequence['name'],identity,'csv','selected')))
        data=io.BytesIO();groups={}
        for job in jobs:groups.setdefault((job['codes'][0]['code_hash'],job['config']['list_size'],channel_key(job['config'].get('channel')),decoder_key(job['config'])),[]).append(job)
        with zipfile.ZipFile(data,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('selected.csv',content)
            for (code,L,ch,dec),tasks in groups.items():archive.writestr(f'code_{code[:12]}_L{L}'+('' if dec=='scl_fast' else '_dec'+dec[:12])+('' if ch=='awgn' else '_ch'+ch[:12])+'.csv',store.csv_bytes(tasks,identity))
            archive.writestr('selection.json',json.dumps(dict(sequence_id=identity,task_ids=body['task_ids'],scope='results'),ensure_ascii=False,indent=2))
        return Response(data.getvalue(),media_type='application/zip',headers=attachment(export_filename(sequence['name'],identity,'zip','groups')))

    @app.get('/api/plot-curves')
    def plot_curves(sequences:str=''):
        ids=sequences.split(',') if sequences else []
        if len(ids)>100 or len(set(ids))!=len(ids):raise ValueError('请选择最多 100 个不同序列')
        values=[]
        for identity in ids:
            seq=store.get_sequence(identity)
            groups={};definitions={}
            for task in seq['tasks']:
                for p in task['points']:
                    key=(p['code_hash'],task['config']['list_size'],decoder_key(task['config']),channel_key(task['config'].get('channel')))
                    definitions[key]=task
                    groups.setdefault(key,[]).append(dict(note=task.get('note',''),snr=p['EbN0_dB'],fer=p['FER'],ber=p.get('BER'),ber_frames=p.get('ber_frames'),bit_errors=p.get('bit_errors'),bit_total=p.get('bit_total'),ber_complete=p.get('ber_complete',False),ci=p['confidence_sequence'],frames=p['frames'],errors=p['errors'],task_id=task['id'],seed=task['config']['seed'],status=p['status'],task_status=task['status'],ci_known=True,**{k:p.get(k) for k in CI_FIELDS}))
            names={c['code_hash']:c['name'] for t in seq['tasks'] for c in t['codes']}
            for (code,L,decoder,ch),points in groups.items():
                representative=definitions[code,L,decoder,ch]
                construction=representative['codes'][0]
                cfg=representative['config']
                channel=cfg.get('channel')
                desc='' if decoder=='scl_fast' else ' · '+decoder_label(cfg)+' · '+decoder[:8]
                suffix='' if ch=='awgn' else ':'+ch
                values.append(dict(id=f"{seq['id']}:{code}:{L}:{decoder}"+suffix,sequence_id=seq['id'],sequence_name=seq['name'],sequence_note=seq.get('note',''),note=construction.get('metadata',{}).get('note',''),code_hash=code,code_name=names[code],N=construction['N'],K=construction['K'],payload=construction['payload'],family=construction['family'],crc=construction['crc'],list_size=L,decoder=cfg['decoder'],decoder_id=decoder,decoder_label=decoder_label(cfg),decoder_parameters=cfg.get('decoder_parameters',{}),programs=cfg.get('programs',{}),channel=channel,channel_id=ch,channel_label=channel_label(channel),label=f"{seq['name']} / {names[code]}{desc} · L={L} · {channel_label(channel)}",points=sorted(points,key=lambda p:p['snr'])))
        return values

    @app.get('/api/plots')
    def plots():return store.plots()

    @app.post('/api/plots/export-code')
    async def plot_code(request:Request):
        body=await request.json()
        content,media,ext=await run_in_threadpool(export_plot_code,body)
        title=body['snapshot'].get('title','FER 曲线')
        stamp=time.strftime('%Y%m%d%H%M%S')+f'{time.time_ns()//1000000%1000:03d}'
        # MATLAB script stems must be identifiers and must not shadow plot().
        name=f"polarsim_plot_{body['language']}_{stamp}.{ext}" if ext!='zip' else export_filename(title,'plot_'+stamp,ext,body['language'])
        return Response(content,media_type=media,headers=attachment(name))

    @app.post('/api/plots')
    def save_plot(body:dict):
        value=body.get('plot')
        if not isinstance(value,dict):raise ValueError('plot 应为对象')
        return store.save_plot(value,body.get('id'))

    @app.post('/api/plots/import-csv')
    def import_plot(body:dict):
        text=body.get('csv')
        if not isinstance(text,str):raise ValueError('csv 应为文本')
        groups={}
        try:
            for row in csv.DictReader(io.StringIO(text.lstrip('\ufeff'))):
                snr=float(row.get('EbN0_dB',row.get('snr','')))
                fer_text=row.get('FER',row.get('fer',''));fer=float(fer_text) if fer_text.strip() else None
                low=float(row.get('CS_lower') or (fer if fer is not None else 0));high=float(row.get('CS_upper') or (fer if fer is not None else 1))
                if not all(math.isfinite(v) for v in (snr,low,high)) or not 0<=low<=high<=1 or fer is not None and (not math.isfinite(fer) or not low<=fer<=high):raise ValueError('CSV 中 SNR/FER/置信区间无效')
                channel=channel_metadata(json.loads(row['channel_json']) if row.get('channel_json','').strip() else None,int(row['N']) if row.get('N','').strip().isdigit() else 16384)
                label=f"{body.get('name','CSV')} / {row.get('label','导入曲线')} · L={row.get('L','?')} · {channel_label(channel)}"
                key=(row.get('sequence_id',''),row.get('code_hash',row.get('label','')),row.get('L',''),row.get('decoder_id') or row.get('decoder',''),channel_key(channel))
                if key not in groups:
                    groups[key]=dict(id='csv:'+uuid.uuid4().hex,label=label,points=[],source='csv',sequence_name=row.get('sequence_name',''),code_name=row.get('code_name',row.get('label','')),decoder=row.get('decoder',''),decoder_id=row.get('decoder_id',row.get('decoder','')),decoder_label=row.get('decoder','')+' '+row.get('decoder_version',''),list_size=row.get('L',''),code_hash=row.get('code_hash',''),channel=channel,channel_id=channel_key(channel),channel_label=channel_label(channel))
                    for field in ('N','K','payload'):
                        value=row.get(field,'')
                        groups[key][field]=int(value) if value.strip().isdigit() else None
                frames=int(row['frames']) if row.get('frames','').strip() else None
                errors=int(row['errors']) if row.get('errors','').strip() else None
                if frames is not None and frames<0 or errors is not None and errors<0 or row.get('metric')!='ber' and frames is not None and errors is not None and errors>frames:raise ValueError('CSV 帧数 / 错误数无效')
                ber=float(row['BER']) if row.get('BER','').strip() else None
                if ber is not None and (not math.isfinite(ber) or not 0<=ber<=1):raise ValueError('CSV BER 应为 0～1 或留空')
                if fer is None and ber is None:raise ValueError('CSV 至少需要 FER 或 BER 数据')
                metrics={key:int(row[key]) if row.get(key,'').strip() else None for key in ('ber_frames','bit_errors','bit_total')}
                if any(v is not None and v<0 for v in metrics.values()) or metrics['bit_errors'] is not None and metrics['bit_total'] is not None and metrics['bit_errors']>metrics['bit_total']:raise ValueError('CSV BER 计数无效')
                stats={k:int(row[k]) if row.get(k,'').strip() else None for k in CI_FIELDS[1:]}
                if any(v is not None and not 0<=v<=10**12 for v in stats.values()):raise ValueError('CSV 片段统计无效')
                stats['confidence_basis']=row.get('confidence_basis','')
                groups[key]['points'].append(dict(snr=snr,fer=fer,ber=ber,**stats,**metrics,ci=[low,high],ci_known=bool(row.get('CS_lower','').strip() and row.get('CS_upper','').strip()),frames=frames,errors=errors,task_id=row.get('task_id',''),seed=row.get('seed',''),status=row.get('status','')))
            if not groups:raise ValueError('CSV 没有数据行')
        except (TypeError,KeyError,ValueError) as exc:raise ValueError(f'CSV 解析失败：{exc}') from None
        for curve in groups.values():curve['points'].sort(key=lambda p:p['snr'])
        return list(groups.values())

    @app.post('/api/delete-intents')
    def delete_intent(request:Request,body:dict):
        kind, identity = body.get('kind'), body.get('id')
        with engine.lock, store.lock:
            if kind == 'code':
                code = next((c for c in store.codes() if c['code_hash'] == identity), None)
                if not code:
                    raise KeyError('码不存在')
                name = code['name']
            elif kind=='sequence':
                sequence=store.get_sequence(identity)
                if exports_in_progress.get(identity) or any(exports_in_progress.get(t['id']) for t in sequence['tasks']):raise ValueError('序列正在导出，请稍后删除')
                if any(t['status'] not in ('paused','completed','failed','initial_done') or engine.busy(t['id']) for t in sequence['tasks']):raise ValueError('请先暂停整个序列并等待在途批次结束')
                name=sequence['name']
            elif kind in ('task','chunks','results'):
                task = store.get_task(identity)
                if exports_in_progress.get(identity):
                    raise ValueError('任务正在打包导出，请等待打包完成后再删除')
                if task['status'] not in ('paused','completed','failed','initial_done') or engine.busy(identity):
                    raise ValueError('请先暂停，并等待在途批次结束后再删除')
                name = task['name']
            else:
                raise ValueError('未知删除类型')
            now = time.time()
            for k in list(intents):
                if intents[k]['expires'] < now:
                    del intents[k]
            token = secrets.token_urlsafe(32)
            intents[token] = dict(kind=kind, id=identity, name=name, expires=now+120,
                                 session=request.cookies.get('polar_session'))
            return dict(token=token, confirm_name=name, expires_seconds=120, irreversible=True,
                        warning='永久删除原始帧，操作不可逆。重建需要原程序及相同环境。' if kind=='chunks' else '此操作不可逆')

    @app.post('/api/delete-confirm')
    def delete_confirm(request:Request,body:dict):
        with engine.lock, store.lock:
            intent = intents.get(body.get('token'))
            if not intent or intent['expires'] < time.time() or intent['session'] != request.cookies.get('polar_session'):
                raise ValueError('删除确认已失效，请重新操作')
            if body.get('confirm_name') != intent['name']:
                raise ValueError('输入的名称不一致，未删除')
            if intent['kind'] != 'code' and engine.busy(intent['id']):
                raise ValueError('任务仍有在途批次')
            if intent['kind'] != 'code' and exports_in_progress.get(intent['id']):
                raise ValueError('任务正在打包导出，请等待打包完成后再删除')
            if intent['kind']=='sequence':
                sequence=store.get_sequence(intent['id'])
                if any(engine.busy(t['id']) or exports_in_progress.get(t['id']) for t in sequence['tasks']):raise ValueError('序列中有在途计算或导出任务')
            if intent['kind']=='chunks':
                job=app.state.archive_jobs.submit(intent['id'],'statistics')
                del intents[body['token']]
                return dict(ok=True,archive_job=job)
            store.delete(intent['kind'], intent['id'])
            engine.contexts.pop(intent['id'], None)
            del intents[body['token']]
        return dict(ok=True)

    from .management_routes import attach
    attach(app,store,engine,exports_in_progress,attachment)
    from .compact_routes import attach as attach_compaction
    attach_compaction(app,store,engine,exports_in_progress)
    from .program_routes import attach as attach_programs
    attach_programs(app,store)
    from .archive_routes import attach as attach_archives
    attach_archives(app,store,engine,exports_in_progress,attachment)
    from .accounts import attach as attach_accounts
    attach_accounts(app,store,engine,auth)
    from . import naming
    naming.attach(app,store)
    from . import results
    results.attach(app,store,attachment)
    from . import comparisons
    comparisons.attach(app,store)
    from . import experiments
    experiments.attach(app,store,attachment)
    from . import templates
    templates.attach(app,store)
    api_tokens.attach(app,store,auth)
    agent_routes.attach(app,store)
    from .docs import configure_openapi
    configure_openapi(app)
    return app
