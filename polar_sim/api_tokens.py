"""Revocable, least-privilege API credentials for a user and a fixed set of actions."""
import hashlib
import hmac
import re
import secrets
import time

from fastapi import Request

from .access import current_id
from .accounts import access_state,profile
from .model import integer

KEY='api_tokens_v1'
TOKEN=re.compile(r'ps1_([0-9a-f]{24})\.([a-zA-Z0-9_-]{43})\Z')
# A grant is an allow-list. Account administration, upgrades, local host
# control and creating more credentials are never delegated to an API token.
GET=r'(?:agent/(?:context|programs|examples|contract)|programs(?:/contract)?|mcp/guide|code-schema|codes|templates(?:/[\w-]+)?|signals/contract|openapi\.json|statistics(?:/curves)?|live/sequences(?:/[\w-]+)?|sequences(?:/[\w-]+(?:/statistics\.csv|/csv|/events)?)?|tasks(?:/[\w-]+(?:/statistics(?:\.csv)?|/csv|/chunks|/scl-errors\.csv)?)?|pairing/(?:tasks|compare)|comparisons/[\w-]+|seeds|plot-curves|plots|crc-suggestions)'
POST={
    'read': r'(?:agent/programs/check|templates/(?:check|from-sequence|[\w-]+/preview)|experiments/preview|comparisons/preview|statistics/curves|sequences/[\w-]+/tasks/preview|codes/normalize|programs/visual)',
    'templates': r'(?:templates|templates/[\w-]+/availability)',
    'run': r'(?:templates/[\w-]+/create|experiments|comparisons|codes(?:/(?:generate|from-matrix|encode|save|[\w-]+/note))?|sequences(?:/[\w-]+/(?:tasks/batch|pause|resume|budget|update))?|tasks/[\w-]+/(?:pause|resume|budget|priority|note)|signals/(?:trace|bits)(?:\.npz)?|programs/preview|seeds/generate|seeds/\d+/preference)',
    'programs': r'(?:programs/(?:import|uninstall(?:/preview)?)|agent/programs/stage)'
}


def allowed(user):
    return ['read','templates']+(['run'] if user['can_run'] else [])+(['programs'] if user['can_import'] else [])


def permitted(session,method,path):
    path=path.rstrip('/')
    if not path.startswith('/api/'):return False
    endpoint=path[5:]
    if method in ('GET','HEAD'):
        return bool(re.fullmatch(GET,endpoint))
    return method=='POST' and any(re.fullmatch(POST[s],endpoint) for s in session['scopes'])


def authenticate(settings,raw):
    match=TOKEN.fullmatch(raw) if isinstance(raw,str) else None
    if not match:return None
    tid=match[1]
    entry=settings.get(KEY,{}).get(tid)
    if not entry or entry['expires']<=time.time():return None
    if not hmac.compare_digest(hashlib.sha256(raw.encode('ascii')).hexdigest(),entry['digest']):return None
    state=access_state(settings)
    user=state['users'].get(entry['owner'])
    if not user or user['disabled'] or user['revision']!=entry['revision']:return None
    person=profile(user,state)
    scopes=[k for k in allowed(person) if k in entry['scopes']]
    if 'read' not in scopes:return None
    return dict(user=person,user_id=person['id'],revision=user['revision'],token_id=tid,scopes=scopes,
                csrf='api:'+tid,expires=entry['expires'])


def _public(key,row):
    return dict(id=key,**{k:row[k] for k in ('name','scopes','created','expires')})


def attach(app,store,auth):
    def browser(request):
        session=request.state.session
        if not session or session.get('token_id'):
            raise PermissionError('请使用浏览器登录以管理访问令牌')
        return session['user']

    @app.get('/api/tokens')
    def list_tokens(request:Request):
        user=browser(request)
        with store.lock:
            rows=[_public(k,row) for k,row in store._settings.get(KEY,{}).items()
                  if row['owner']==current_id() and row['revision']==user['revision'] and row['expires']>time.time()]
        return dict(items=sorted(rows,key=lambda row:-row['created']),available=allowed(user),limit=16)

    @app.post('/api/tokens')
    def create_token(request:Request,body:dict):
        user=browser(request)
        if set(body)-{'name','days','scopes','password'}:
            raise ValueError('访问令牌设置含未知字段')
        name=body.get('name')
        if not isinstance(name,str) or not 1<=len(name.strip())<=60 or any(ord(c)<32 for c in name):
            raise ValueError('请输入 1～60 字符的令牌名称')
        days=integer(body.get('days',30),'days',1,365)
        scopes=body.get('scopes',['read'])
        if (not isinstance(scopes,list) or not scopes or any(type(k)!=str or k not in allowed(user) for k in scopes)
                or len(set(scopes))!=len(scopes)):
            raise ValueError('令牌权限超出当前用户可用范围')
        # Require a fresh interactive confirmation before issuing a long-lived credential.
        verified=auth.authenticate(body.get('password'),request.client.host if request.client else 'unknown',user['email'])
        if verified['id']!=user['id'] or verified['revision']!=user['revision']:
            raise PermissionError('账号已更改，请重新登录')
        scopes=[s for s in allowed(verified) if s in scopes or s=='read']
        with store.lock:
            now=time.time()
            people=auth.state['users']
            current=people.get(user['id'])
            if not current or current['disabled'] or current['revision']!=user['revision']:
                raise PermissionError('账号已更改，请重新登录')
            data={k:row for k,row in store._settings.get(KEY,{}).items() if
                  row['expires']>now and people.get(row['owner'],{}).get('revision')==row['revision']}
            if sum(row['owner']==current_id() for row in data.values())>=16:
                raise ValueError('每个账号最多保留 16 个有效令牌，请先撤销旧令牌')
            tid=secrets.token_hex(12)
            secret='ps1_'+tid+'.'+secrets.token_urlsafe(32)
            row=dict(name=name.strip(),created=now,expires=now+days*86400,scopes=scopes,owner=current_id(),
                     revision=user['revision'],digest=hashlib.sha256(secret.encode('ascii')).hexdigest())
            data[tid]=row
            store.set_setting(KEY,data)
        return dict(_public(tid,row),token=secret)

    @app.post('/api/tokens/{identity}/revoke')
    def revoke_token(request:Request,identity:str):
        browser(request)
        with store.lock:
            data=dict(store._settings.get(KEY,{}))
            if data.get(identity,{}).get('owner')!=current_id():raise KeyError('访问令牌不存在')
            del data[identity]
            store.set_setting(KEY,data)
        return dict(revoked=True)
