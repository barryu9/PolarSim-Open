"""Portable lifecycle and backup management API."""
import hmac
import hashlib
import secrets
import time
import zipfile
import json
import shutil
import uuid
import threading
from fastapi import Request
from fastapi.responses import FileResponse, Response, JSONResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from . import backup_service

def attach(app,store,engine,exports,attachment):
    import asyncio
    from .backup_jobs import BackupJobs, TERMINAL
    jobs=BackupJobs(store,exports)
    app.state.backup_jobs=jobs
    updates={}
    uploads={}
    upload_lock=threading.Lock()
    def expire_upload(key):
        with upload_lock:
            record=uploads.pop(key,None)
        if record:record['path'].unlink(missing_ok=True)
    def recover_file(path):
        try:return backup_service.restore(store,path)
        except (zipfile.BadZipFile,KeyError,TypeError,AttributeError,UnicodeError,RuntimeError) as exc:
            raise ValueError('备份格式异常或内容损坏，未发布恢复序列') from exc
    shutdown_lock=threading.Lock()

    @app.post('/api/backups/jobs',status_code=202)
    async def submit_backup(request:Request):
        body=await request.json()
        return await run_in_threadpool(jobs.submit,body.get('sequence_ids'),body.get('rate_mib_s',64))

    @app.get('/api/backups/jobs')
    def list_backup_jobs():
        return jobs.list()

    @app.get('/api/backups/jobs/{key}')
    def backup_status(key:str):
        return jobs.get(key)

    @app.post('/api/backups/jobs/{key}/cancel')
    def cancel_backup(key:str):
        return jobs.cancel(key)

    def download(key,discard):
        from .web import export_filename
        path=jobs.claim(key)
        row=jobs.get(key)
        names=row.get('names',[])
        label=names[0] if len(names)==1 else '序列集合'
        filename=export_filename(label,row['sequence_ids'][0],'zip','backup')
        return FileResponse(path,media_type='application/zip',headers=attachment(filename),
                            background=BackgroundTask(jobs.finish_transfer,key,discard))

    @app.get('/api/backups/jobs/{key}/download')
    def download_job(key:str):
        return download(key,False)

    async def await_legacy(request):
        body=await request.json()
        row=await run_in_threadpool(jobs.submit,body.get('sequence_ids'))
        while row['status'] not in TERMINAL:
            await asyncio.sleep(.2)
            row=jobs.get(row['id'])
        if row['status']!='ready':raise ValueError(row.get('error') or '备份未成功')
        return row['id']

    @app.post('/api/backups/sequences/prepare')
    async def prepare_backup(request:Request):
        key=await await_legacy(request)
        return dict(download_url='/api/backups/sequences/download/'+key)

    @app.get('/api/backups/sequences/download/{token}')
    def download_backup(token:str):
        return download(token,True)
    @app.get('/enhancements.js',include_in_schema=False)
    def enhancements_js():
        from .web import STATIC
        return FileResponse(STATIC/'enhancements.js',media_type='application/javascript')

    @app.get('/backups',include_in_schema=False)
    def backups_page():
        from .web import STATIC
        return FileResponse(STATIC/'index.html',media_type='text/html')

    @app.get('/api/backups/codes')
    def backup_codes():
        content=json.dumps(dict(schema_version=1,codes=store.codes()),ensure_ascii=False,indent=2)+'\n'
        return Response(content,media_type='application/json',headers=attachment(store.new_id('code_library')+'.json'))

    @app.post('/api/backups/import-codes')
    async def import_codes(request:Request):
        body=await request.json();raw=body.get('json')
        if isinstance(raw,str):raw=json.loads(raw.lstrip('\ufeff'))
        if isinstance(raw,dict) and 'codes' in raw:raw=raw['codes']
        if not isinstance(raw,list):raw=[raw]
        from .model import normalize_code
        if not 1<=len(raw)<=1000:raise ValueError('一次导入 1～1000 个码')
        codes=[normalize_code(c) for c in raw]
        with store.lock:
            known={c['code_hash'] for c in store.codes()};fresh=[];skipped=[]
            for c in codes:
                if c['code_hash'] in known:skipped.append(dict(name=c['name'],code_hash=c['code_hash']))
                else:fresh.append(c);known.add(c['code_hash'])
            if skipped and not body.get('skip_duplicates',False):raise ValueError('存在重复码，整批未导入：'+', '.join(c['name'] for c in skipped))
            imported=store.import_codes(fresh) if fresh else []
        return dict(imported=imported,skipped=skipped)

    @app.post('/api/backups/sequences')
    async def backup_sequences(request:Request):
        return download(await await_legacy(request),True)

    @app.post('/api/backups/restore')
    async def restore_sequences(request:Request,preview:bool=False):
        if 'application/zip' not in request.headers.get('content-type',''):raise ValueError('请上传 application/zip 格式的序列备份')
        path=store.root/'exports'/('upload_'+uuid.uuid4().hex+'.zip');size=0
        maximum=min(shutil.disk_usage(store.root).free*.4,backup_service.MAX_PAYLOAD+8*1024**3)
        keep=False;checksum=hashlib.sha256()
        try:
            with path.open('wb') as target:
                async for part in request.stream():
                    size+=len(part)
                    if size>maximum:raise ValueError('备份过大或恢复磁盘空间不足')
                    checksum.update(part)
                    await run_in_threadpool(target.write,part)
            plan=await run_in_threadpool(backup_service.restore_plan,path,shutil.disk_usage(store.root).free)
            if not preview:return await run_in_threadpool(recover_file,path)
            token=secrets.token_urlsafe(32)
            with upload_lock:
                if len(uploads)>=4:raise ValueError('已有待确认恢复任务，请稍后重试')
                uploads[token]=dict(path=path,session=request.cookies.get('polar_session'),expires=time.monotonic()+300,
                                    sha256=checksum.hexdigest())
            asyncio.get_running_loop().call_later(300,expire_upload,token)
            keep=True
            return dict(**plan,token=token,sha256=checksum.hexdigest(),expires_seconds=300)
        finally:
            if not keep:path.unlink(missing_ok=True)

    @app.post('/api/backups/restore/confirm')
    def confirm_restore(request:Request,body:dict):
        token=body.get('token')
        with upload_lock:
            entry=uploads.get(token) if isinstance(token,str) else None
            if not entry or entry['session']!=request.cookies.get('polar_session') or entry['expires']<time.monotonic():
                raise ValueError('恢复预览已失效，请重新上传')
            del uploads[token]
        try:
            if body.get('cancel') is True:return dict(cancelled=True)
            from .io_utils import file_sha
            if body.get('sha256')!=entry['sha256'] or file_sha(entry['path'])!=entry['sha256']:
                raise ValueError('上传的 ZIP 已发生变化，已取消恢复')
            return recover_file(entry['path'])
        finally:entry['path'].unlink(missing_ok=True)

    def clear_uploads():
        with upload_lock:keys=list(uploads)
        for key in keys:expire_upload(key)
    app.state.clear_uploads=clear_uploads

    @app.post('/api/updates/upload')
    async def upload_update(request:Request):
        from . import update_service
        if 'application/zip' not in request.headers.get('content-type',''):raise ValueError('请选择完整 ZIP 更新包')
        root=update_service.install_root();directory=root/'updates';directory.mkdir(exist_ok=True)
        token=uuid.uuid4().hex;path=directory/(token+'.zip');size=0
        maximum=min(shutil.disk_usage(root).free*.4,1024**3)
        try:
            with path.open('xb') as stream:
                async for data in request.stream():
                    size+=len(data)
                    if size>maximum:raise ValueError('更新包过大或磁盘空间不足')
                    stream.write(data)
            result=await run_in_threadpool(update_service.inspect_archive,path)
        except BaseException:path.unlink(missing_ok=True);raise
        updates[token]=dict(path=path,owner=request.cookies.get('polar_session'))
        return dict(result,token=token)

    @app.post('/api/updates/apply')
    async def apply_update(request:Request):
        from . import update_service
        body=await request.json();token=body.get('token');entry=updates.get(token)
        if not entry or entry['owner']!=request.cookies.get('polar_session'):raise ValueError('请先上传并检查更新包')
        await run_in_threadpool(update_service.inspect_archive,entry['path'])
        result=update_service.launch_update(update_service.install_root(),entry['path'])
        updates.pop(token,None)
        return result

    def request_exit():
        if not getattr(app.state,'shutdown',None):raise ValueError('此运行入口不支持安全退出，请使用便携版安全启动')
        with shutdown_lock:
            if not getattr(app.state,'shutdown_requested',False):
                app.state.shutdown_requested=True;engine.stop_event.set();store.event(None,'safe_shutdown','安全退出请求：停止新分配，等待在途批次与磁盘提交')
                # Keep HTTP alive while draining, so success means durable data is safe to copy.
                if hasattr(app.state, 'compact_jobs'):
                    app.state.compact_jobs.close()
                app.state.archive_jobs.close()
                jobs.close()
                engine.stop()
                app.state.shutdown()
        return JSONResponse(dict(stopping=True,committed=True,message='在途批次已提交，服务正在退出；下次安全启动将继续未完成任务'),status_code=202)

    @app.post('/api/system/shutdown')
    def shutdown():return request_exit()

    @app.post('/api/local/stop')
    def local_stop(request:Request):
        token=getattr(app.state,'local_token',None)
        if not token or request.client.host not in ('127.0.0.1','::1') or not hmac.compare_digest(request.headers.get('x-local-token',''),token):raise PermissionError('本地控制凭据无效')
        return request_exit()


