"""Identity of the current request. Background computation sees the entire queue."""
from contextvars import ContextVar
import re

LOCAL = 'local'
principal = ContextVar('polarsim_user', default=None)
DEFAULT_GROUPS = {
    'admin': dict(priority=2, can_import=True, can_run=True),
    'researcher': dict(priority=1, can_import=False, can_run=True),
    'author': dict(priority=1, can_import=False, can_run=True),
    'guest': dict(priority=1, can_import=False, can_run=False)
}


def current_id():
    return (principal.get() or {}).get('id', LOCAL)


def owner(sequence):
    return sequence.get('owner_id', LOCAL)


def visible(sequence):
    user = principal.get()
    return user is None or user['id'] == owner(sequence)


def check_owner(sequence):
    if not visible(sequence):
        raise KeyError('序列不存在')


def require_admin():
    if (principal.get() or {}).get('group') != 'admin':
        raise PermissionError('仅管理员可以执行此操作')


def require_import():
    if not (principal.get() or {}).get('can_import'):
        raise PermissionError('仅管理员和获授权的用户组可以导入第三方程序')


def safe_user(identity):
    if identity != LOCAL and not re.fullmatch(r'[a-f0-9]{32}', identity or ''):
        raise ValueError('用户标识无效')
    return identity


def user_path(root, identity=None):
    key = safe_user(identity or current_id())
    return root if key == LOCAL else root/'users'/key


def setting_key(key, identity=None):
    key_id = safe_user(identity or current_id())
    return key if key_id == LOCAL else f'users/{key_id}/{key}'


def group_policy(group, state):
    return state.get('groups', {}).get(group, DEFAULT_GROUPS.get(group, DEFAULT_GROUPS['guest']))


def is_active(identity, state):
    if identity == LOCAL:
        return True
    account = state.get('users', {}).get(identity)
    return bool(account and not account['disabled'] and group_policy(account['group'], state)['can_run'])


def weight(identity, state):
    account = state.get('users', {}).get(identity, {})
    policy = group_policy(account.get('group', 'admin'), state)
    return account.get('priority') or policy['priority']
