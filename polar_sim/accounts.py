"""Email accounts, resource groups and revocable interactive sessions."""
from copy import deepcopy
import hashlib
import hmac
import re
import secrets
import threading
import time
import uuid

from .access import LOCAL, DEFAULT_GROUPS, group_policy
from .io_utils import atomic_json
from .model import integer


def email_address(value):
    if not isinstance(value, str):
        raise ValueError('请填写邮箱地址')
    value = value.strip().casefold()
    if len(value) > 254 or not re.fullmatch(
            r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
            r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", value, re.ASCII):
        raise ValueError('请输入有效的邮箱地址')
    name = value.split('@')[0]
    if name.startswith('.') or name.endswith('.') or '..' in name:
        raise ValueError('请输入有效的邮箱地址')
    return value


def credential(password):
    if not isinstance(password, str) or not 10 <= len(password) <= 256 or password.isspace():
        raise ValueError('密码长度应为 10～256 个字符，不能全为空白')
    salt = secrets.token_hex(24)
    return dict(salt=salt, rounds=600000, hash=hashlib.pbkdf2_hmac(
        'sha256', password.encode(), bytes.fromhex(salt), 600000).hex())


def verify_password(auth, password):
    if not isinstance(password, str) or len(password)>256:
        return False
    value = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(auth['salt']),
                               auth.get('rounds', 350000)).hex()
    return hmac.compare_digest(value, auth['hash'])


def access_state(settings):
    """Existing installations own every unlabelled sequence. Do not rewrite their files."""
    if 'access_v1' in settings:
        return settings['access_v1']
    users = {}
    if settings.get('auth'):
        users[LOCAL] = dict(id=LOCAL, email='', group='admin', disabled=False, priority=None,
                            credential=settings['auth'], revision=1, created=0)
    return dict(users=users, groups=deepcopy(DEFAULT_GROUPS), registration=False, show_activity=True)


def profile(user, state):
    policy = group_policy(user['group'], state)
    return {k:user[k] for k in ('id','email','group','created','disabled','priority','revision')} | dict(
        can_import=user['group']=='admin' or policy['can_import'], can_run=policy['can_run'],
        weight=user['priority'] or policy['priority'], admin=user['group']=='admin')


def by_email(state, email):
    return next((u for u in state['users'].values() if u['email']==email), None)


def _priority(value):
    return None if value is None else integer(value, '用户权重', 1, 16)


def _validate_group(state, group):
    if not isinstance(group,str) or group not in state['groups']:
        raise ValueError('用户组不存在')
    return group


class Auth:
    def __init__(self, store, *, bootstrap=True):
        self.store, self.sessions = store, {}
        self.session_lock = threading.RLock()
        self.initialized = bool(access_state(store._settings)['users'])
        self.bootstrap = store.setting('bootstrap')
        if bootstrap and not self.bootstrap and not self.initialized:
            self.bootstrap = secrets.token_urlsafe(24)
            store.set_setting('bootstrap', self.bootstrap)
            atomic_json(store.root/'first_login.json', dict(setup_token=self.bootstrap,
                instruction='首次访问 Web 界面时输入此一次性初始化码，再设置管理员邮箱和密码。'))
        self.failed = {}

    @property
    def state(self):
        return access_state(self.store._settings)

    def _save(self, state):
        settings = dict(self.store._settings, access_v1=state, auth=state['users'][LOCAL]['credential'], bootstrap=None)
        self.store._write(self.store.root/'settings.json', settings)
        self.store._settings = settings

    def setup(self, token, password, email=None):
        with self.store.lock:
            if self.state['users']:
                raise ValueError('管理员已初始化，不能覆盖')
            if not self.bootstrap or not isinstance(token, str) or not token.isascii() or not hmac.compare_digest(token, self.bootstrap):
                raise PermissionError('初始化码不正确')
            state = deepcopy(self.state)
            state['users'][LOCAL] = dict(id=LOCAL, email='' if email is None else email_address(email),
                credential=credential(password), group='admin', priority=None, disabled=False,
                revision=1, created=time.time())
            self._save(state)
            (self.store.root/'first_login.json').unlink(missing_ok=True)
            self.bootstrap = None
            self.initialized = True

    def authenticate(self, password, client, email=None):
        now = time.time()
        if not self.initialized:
            raise PermissionError('请先初始化管理员')
        email = '' if email in ('',None) else email_address(email)
        state = self.state
        user = by_email(state, email)
        key = (client, email)
        with self.session_lock:
            failures = [t for t in self.failed.get(key, []) if now-t<300]
            if len(failures)>=10:
                raise PermissionError('登录失败过多，请 5 分钟后重试')
            if len(self.failed)>=2048:
                self.failed.pop(next(iter(self.failed)))
            self.failed[key]=failures+[now]
        valid = verify_password((user or state['users'][LOCAL])['credential'], password)
        if not user or not valid or user['disabled']:
            raise PermissionError('邮箱或密码不正确，或账号已停用')
        with self.session_lock:
            self.failed.pop(key,None)
        return profile(user, state)

    def login(self, password, client, email=None):
        user = self.authenticate(password, client, email)
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        now=time.time()
        with self.session_lock:
            self.sessions = {k:v for k,v in self.sessions.items() if v['expires']>now}
            if len(self.sessions)>=4096:
                self.sessions.pop(next(iter(self.sessions)))
            self.sessions[token] = dict(csrf=csrf, expires=now+24*3600, user_id=user['id'], revision=user['revision'])
        return token, csrf

    def session(self, request):
        token = request.cookies.get('polar_session')
        with self.session_lock:
            session = self.sessions.get(token)
            if not session or session['expires']<=time.time():
                return None
            state = self.state
            user = state['users'].get(session['user_id'])
            if not user or user['disabled'] or user['revision']!=session['revision']:
                self.sessions.pop(token,None)
                return None
            return dict(session, user=profile(user, state))

    def create(self, body, *, register=False):
        if not self.initialized or (register and not self.state['registration']):
            raise PermissionError('管理员未开放注册')
        if set(body)-({'email','password'} if register else {'email','password','group','priority'}):
            raise ValueError('账号字段无效')
        email = email_address(body.get('email'))
        secure = credential(body.get('password'))
        with self.store.lock:
            state = deepcopy(self.state)
            if register and not state['registration']:
                raise PermissionError('管理员未开放注册')
            if by_email(state,email):
                raise ValueError('邮箱已被使用')
            group = _validate_group(state,body.get('group','researcher'))
            user = dict(id=uuid.uuid4().hex, email=email, credential=secure, revision=1, group=group,
                        priority=_priority(body.get('priority')), disabled=False, created=time.time())
            state['users'][user['id']]=user
            self._save(state)
            return profile(user,state)

    def edit(self, identity, body, *, own=False):
        allowed = {'email','password','current_password'} if own else {'email','password','group','priority','disabled'}
        if not body or set(body)-allowed:
            raise ValueError('账号更新字段无效')
        with self.store.lock:
            state=deepcopy(self.state)
            user=state['users'].get(identity)
            if not user:
                raise KeyError('用户不存在')
            if own:
                if not verify_password(user['credential'],body.get('current_password')):
                    raise PermissionError('当前密码不正确')
            elif user['group']=='admin':
                raise PermissionError('不能变更其他管理员或通过管理入口修改自己')
            if 'email' in body:
                email = email_address(body['email'])
                if (by_email(state,email) or user)['id']!=identity:
                    raise ValueError('邮箱已被使用')
                user['email']=email
            if 'password' in body:
                user['credential']=credential(body['password'])
            if 'priority' in body:
                user['priority']=_priority(body['priority'])
            if 'disabled' in body:
                if type(body['disabled']) is not bool:
                    raise ValueError('停用状态应为布尔值')
                user['disabled']=body['disabled']
            if 'group' in body:
                user['group']=_validate_group(state,body['group'])
            if user['disabled'] and user['group']=='admin':
                raise ValueError('请先启用账号，再提升为管理员')
            if set(body) & {'email','password','disabled','group'}:
                user['revision']+=1
            self._save(state)
            return profile(user,state)


    def configure(self, body):
        if not body or set(body)-{'show_activity','registration'} or any(type(v) is not bool for v in body.values()):
            raise ValueError('注册和活动显示设置应为布尔值')
        with self.store.lock:
            state = deepcopy(self.state)
            state.update(body)
            if state['registration'] and state['groups']['researcher']['can_import']:
                raise ValueError('开放注册前请撤销默认用户组的导入授权，或改为授权独立组')
            self._save(state)
            return self.public()

    def save_group(self, name, body):
        if (not re.fullmatch(r'[a-z][a-z0-9_-]{1,30}',name) or name=='admin' or
                set(body) != {'priority','can_import','can_run'} or
                any(type(body[k]) is not bool for k in ('can_run','can_import'))):
            raise ValueError('用户组标识为 2～31 位小写字母、数字、短横线或下划线，以字母开头。管理员组不可更改')
        priority = integer(body['priority'],'组权重',1,16)
        with self.store.lock:
            state=deepcopy(self.state)
            if body['can_import'] and name=='researcher' and state['registration']:
                raise ValueError('开放注册时请授权单独的导入组')
            if name not in state['groups'] and len(state['groups'])>=64:
                raise ValueError('用户组数量已达上限')
            old=state['groups'].get(name)
            state['groups'][name]=dict(body,priority=priority)
            if old and (old['can_run']!=body['can_run'] or old['can_import']!=body['can_import']):
                for user in state['users'].values():
                    if user['group']==name:user['revision']+=1
            self._save(state)
            return state['groups'][name]

    def public(self):
        state=self.state
        return dict(initialized=self.initialized, registration=state['registration'],
                    legacy_login=self.initialized and not state['users'][LOCAL]['email'])

    def administration(self):
        state = self.state
        return dict(users=[profile(u,state) for u in state['users'].values()],
                    groups=state['groups'],show_activity=state['show_activity'],
                    registration=state['registration'])


def permitted(user, method, path):
    if user['admin']:
        return True
    if path.startswith(('/api/admin/', '/api/updates/', '/api/verification/start')) or path in {
            '/api/files/reload', '/api/system/shutdown', '/api/resources', '/api/programs/availability',
            '/api/local/stop'}:
        return False
    if path=='/api/tokens' or path.startswith('/api/tokens/') or path=='/api/agent/programs/check':
        return True
    if path in ('/api/programs/import','/api/programs/uninstall/preview','/api/programs/uninstall','/api/agent/programs/stage'):
        return user['can_import']
    if method in ('GET','HEAD'):
        return True
    if path=='/api/templates' or (path.startswith('/api/templates/') and not path.rstrip('/').endswith('/create')):
        return True
    if path.startswith('/api/seeds/') and path.endswith('/preference'):return True
    if path in ('/api/experiments/preview','/api/statistics/curves','/api/comparisons/preview','/api/programs/visual','/api/naming','/api/auth/logout','/api/auth/profile','/api/programs/preference'):
        return True
    return user['can_run']


def attach(app, store, engine, auth):
    from .access import principal, require_admin
    from fastapi.responses import FileResponse
    from .web import STATIC

    @app.get('/accounts', include_in_schema=False)
    def accounts_page():
        return FileResponse(STATIC/'index.html',media_type='text/html')

    @app.post('/api/auth/register')
    def register(body: dict):
        auth.create(body, register=True)
        return dict(ok=True)

    @app.post('/api/auth/profile')
    def update_self(body: dict):
        return auth.edit(principal.get()['id'],body,own=True)

    @app.get('/api/admin/accounts')
    def list_accounts():
        require_admin()
        return auth.administration()

    @app.post('/api/admin/accounts')
    def create_account(body: dict):
        require_admin()
        result=auth.create(body)
        store.event(None,'account_created','已创建账号',details=dict(user_id=result['id'],group=result['group']))
        return result

    @app.post('/api/admin/accounts/{identity}')
    def update_account(identity: str, body: dict):
        require_admin()
        with engine.lock:
            result=auth.edit(identity,body)
            engine.pause_unauthorized()
        store.event(None,'account_updated','已变更账号设置',details=dict(user_id=identity,fields=sorted(body)))
        return result

    @app.post('/api/admin/groups/{name}')
    def save_group(name: str, body: dict):
        require_admin()
        with engine.lock:
            result=auth.save_group(name,body)
            engine.pause_unauthorized()
        store.event(None,'group_updated','已变更用户组权限',details=dict(group=name,**result))
        return result

    @app.post('/api/admin/policy')
    def policy(body: dict):
        require_admin()
        auth.configure(body)
        return auth.administration()


def local_importer(data, email, password):
    """Validate a local operator without launching a web service or persisting a session."""
    import json
    path = data.resolve() / 'settings.json'

    def load():
        if not path.is_file():
            raise PermissionError('请先初始化该安装的管理员账号')
        return access_state(json.loads(path.read_text(encoding='utf-8-sig')))

    state = load()
    user = by_email(state, email_address(email) if email else '')
    if not user or not verify_password(user['credential'],password):
        raise PermissionError('请使用有导入权限的账号和正确密码')
    identity, revision = user['id'], user['revision']

    def authorize():
        current = load()
        record = current['users'].get(identity)
        if (not record or record['revision']!=revision or record['disabled']
                or not profile(record,current)['can_import']):
            raise PermissionError('仅管理员和获授权的用户组可以导入第三方程序')
        return identity
    authorize()
    return authorize
