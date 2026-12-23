"""Run-bound password maintenance messages protected by current-user DPAPI."""
import base64
import json

from .host_control_files import HostControlError, valid_id
from .host_credentials import _crypt

PURPOSE = b'dental-host-password-change-v1'


def password_command(value):
    if (not isinstance(value, dict) or set(value) != {'action', 'protected_passwords'}
            or value['action'] != 'password-change'
            or not isinstance(value['protected_passwords'], str)
            or not 1 <= len(value['protected_passwords']) <= 44000):
        raise HostControlError('Invalid password maintenance message')
    try:
        base64.b64decode(value['protected_passwords'], validate=True)
    except ValueError as exc:
        raise HostControlError('Invalid password maintenance encoding') from exc
    return value


def protect_change(current, replacement, run_id, request_id):
    if not valid_id(run_id) or not valid_id(request_id):
        raise HostControlError('Password maintenance identity required')
    if (not isinstance(current, str) or not isinstance(replacement, str)
            or not current or len(replacement) < 12
            or len(current.encode('utf-8')) > 8192 or len(replacement.encode('utf-8')) > 8192):
        raise HostControlError('Invalid password length')
    payload = json.dumps(dict(current=current, replacement=replacement,
                             run_id=run_id, request_id=request_id), ensure_ascii=False).encode('utf-8')
    protected = _crypt(payload, protect=True, purpose=PURPOSE)
    return dict(action='password-change', protected_passwords=base64.b64encode(protected).decode('ascii'))


def apply_change(login, value, run_id, request_id):
    password_command(value)
    try:
        raw = _crypt(base64.b64decode(value['protected_passwords'], validate=True), protect=False, purpose=PURPOSE)
        payload = json.loads(raw)
        if (not isinstance(payload, dict) or set(payload) != {'current', 'replacement', 'run_id', 'request_id'}
                or payload['run_id'] != run_id or payload['request_id'] != request_id
                or not isinstance(payload['current'], str) or not isinstance(payload['replacement'], str)
                or not payload['current'] or len(payload['replacement']) < 12
                or len(payload['current'].encode('utf-8')) > 8192
                or len(payload['replacement'].encode('utf-8')) > 8192):
            raise ValueError('Invalid bound payload')
        login.change_password(payload['current'], payload['replacement'])
    except (ValueError, OSError, TypeError, KeyError) as exc:
        raise HostControlError('Password change failed; inspect the receipt before retrying') from exc
    return dict(password_changed=True, sessions_revoked=True, login_required=True)
