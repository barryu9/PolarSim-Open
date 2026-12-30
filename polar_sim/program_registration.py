"""Version registration is separate from the immutable runtime and task snapshots."""
from contextlib import contextmanager
from datetime import datetime,timezone
import json
import os
import secrets
import threading
import time

from . import programs
from .io_utils import atomic_json

_LOCK=threading.Lock()
_STATE='registration.json'


@contextmanager
def changes(root):
    """Serialize the installer CLI and web/MCP writers, even in different processes."""
    with _LOCK:
        root.mkdir(parents=True,exist_ok=True)
        path=root/'.registrations.lock'
        if path.resolve()!=path:
            raise ValueError('程序注册锁不能指向其他目录')
        with path.open('a+b') as f:
            if f.tell()==0:
                f.write(b'1')
                f.flush()
            f.seek(0)
            try:
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(f.fileno(),msvcrt.LK_LOCK,1)
                else:
                    import fcntl
                    fcntl.flock(f,fcntl.LOCK_EX)
            except OSError as exc:
                raise ValueError('其他用户正在更改程序库，请稍后重试') from exc
            try:
                yield
            finally:
                if os.name=='nt':
                    msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
                else:
                    fcntl.flock(f,fcntl.LOCK_UN)


def registration(key,fingerprint=None):
    """Pre-2.8 installations have no record. Corruption never re-enables a version."""
    folder=programs.directory()/key
    p=folder/_STATE
    if not p.exists() and not p.is_symlink():
        return dict(installed=True,revision=0)
    try:
        row=json.loads(programs._read(folder,_STATE,2048))
        if (not isinstance(row,dict) or row.get('program')!=key or type(row.get('installed')) is not bool
                or type(row.get('revision')) is not int or row['revision']<1
                or not isinstance(row.get('sha256'),str) or not programs.HASH.fullmatch(row['sha256'])
                or fingerprint is not None and fingerprint!=row['sha256']):
            raise ValueError()
        return row
    except (OSError,ValueError,RecursionError) as exc:
        raise ValueError('程序注册记录无效或指纹有变化，请核对本机程序库') from exc


def require_registered(key,fingerprint):
    state=registration(key,fingerprint)
    if not state['installed']:
        raise ValueError(key+' 已卸载，不能用于新建任务，请重新导入原版或另选版本')
    return state


def record(key,fingerprint,installed):
    folder=programs.directory()/key
    state=registration(key,fingerprint)
    if (folder.resolve()!=folder or not folder.is_dir() or
            any((folder/n).is_symlink() for n in (_STATE,_STATE+'.tmp'))):
        raise ValueError('程序安装位置无效')
    if state['installed']==installed:
        raise ValueError('注册状态已改变，请刷新程序列表')
    row=dict(program=key,sha256=fingerprint,installed=installed,revision=state['revision']+1,
             changed_at=datetime.now(timezone.utc).isoformat())
    atomic_json(folder/_STATE,row)
    return row


def selected(kind,identity,version,fingerprint):
    key=programs._key(kind,identity,version)
    if (kind,identity) in programs.builtins():
        raise ValueError('内置程序不能更新或卸载，请随仿真管理器升级')
    ref=programs.resolve(kind,identity,version)
    if fingerprint!=ref['sha256']:
        raise ValueError('程序指纹不匹配，请重新扫描')
    state=require_registered(key,fingerprint)
    return key,state['revision']


def check_update(item,previous_key,previous_sha256):
    if previous_key is None and previous_sha256 is None:
        return
    if not isinstance(previous_key,str) or len(previous_key.split('/'))!=3:
        raise ValueError('请选择要更新的已安装版本')
    kind,identity,version=previous_key.split('/')
    selected(kind,identity,version,previous_sha256)
    if (kind,identity)!=(item['kind'],item['id']):
        raise ValueError('更新包必须使用相同的程序类型和 ID')
    existing=programs.directory()/kind/identity
    def number(v):
        return tuple(map(int,v.split('.')))
    newest=max(number(p.name) for p in existing.iterdir() if programs.VERSION.fullmatch(p.name) and p.is_dir())
    if number(item['version'])<=newest:
        raise ValueError('更新包版本须高于已发布的所有本机版本。恢复原版请使用导入程序')


class Uninstall:
    def __init__(self):
        self.pending={}

    def preview(self,body,session):
        key,rev=selected(body.get('kind'),body.get('id'),body.get('version'),body.get('sha256'))
        now=time.monotonic()
        self.pending={t:x for t,x in self.pending.items() if x[0]>now}
        if len(self.pending)>=256:
            self.pending.pop(next(iter(self.pending)))
        token=secrets.token_urlsafe(32)
        self.pending[token]=(now+180,session,key,rev,body['sha256'])
        return dict(token=token,expires_seconds=180,program=key,retains_runtime=True,
                    effects=['remove_from_shared_catalog','block_new_tasks','preserve_existing_tasks'])

    def confirm(self,body,session):
        token=body.get('token')
        intent=self.pending.get(token) if isinstance(token,str) else None
        key,rev=selected(body.get('kind'),body.get('id'),body.get('version'),body.get('sha256'))
        if (not intent or intent[0]<time.monotonic() or intent[1:]!=(session,key,rev,body['sha256'])
                or body.get('confirm')!=key):
            raise ValueError('卸载确认已失效或版本不符，请重新预览')
        del self.pending[token]
        return dict(record(key,body['sha256'],False),retains_runtime=True)
