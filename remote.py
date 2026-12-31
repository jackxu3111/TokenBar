"""Manage vendor-agnostic TokenBar remote sources (HTTP, SSH, and offline snapshots)."""
import argparse
import base64
import ctypes
import datetime as dt
from ctypes import wintypes
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zlib

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import collect  # noqa: E402

HEX16_RE = re.compile(r'^[0-9a-f]{16}$')
APP_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,31}$')
MODEL_RE = re.compile(r'^[\w./:@+\-]{1,140}$')
TOKEN_RE = re.compile(r'^[\x21-\x7e]{1,512}$')
SSH_TARGET_RE = re.compile(r'^[A-Za-z0-9._@:\[\]-]{1,200}$')
SSH_PYTHON_RE = re.compile(r'^(?:/[A-Za-z0-9._+-]+(?:/[A-Za-z0-9._+-]+)*|[A-Za-z0-9._+-]{1,64})$')
VALID_KINDS = ('http', 'ssh', 'snapshot')
MAX_HTTP_BYTES = 64 * 1024 * 1024
MAX_DECOMPRESSED_BYTES = 64 * 1024 * 1024
MAX_SSH_STDOUT_BYTES = 64 * 1024 * 1024
MAX_SSH_STDERR_BYTES = 256 * 1024
MAX_SNAPSHOT_BYTES = 64 * 1024 * 1024
MAX_CONFIG_JSON_BYTES = 256 * 1024
MAX_EVENTS = 500_000
MAX_ID_LEN = 256
MAX_COUNT = 10 ** 12
MAX_TIME = 4102444800
SUPPORTED_SCHEMA = 'tokenbar.remote.v1'
DEVICE_SCHEMA = 'tokenbar.device.v1'
AGENT_SCRIPT = Path(__file__).resolve().parent / 'remote_agent.py'
SECRET_SERVICE = 'org.tokenbar.TokenBar.remote'
_SECRET_STORE_OVERRIDE = None
_TAILSCALE_NET = ipaddress.ip_network('100.64.0.0/10')
_DPAPI_ENTROPY = b'TokenBar.RemoteToken.v1'
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_READ_CHUNK = 65536


class RemoteError(Exception):
    pass


def _write_atomic_private(path, text):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.remote_secrets.', dir=str(target.parent))
    try:
        if os.name == 'posix':
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            try:
                os.fsync(stream.fileno())
            except OSError:
                pass
        os.replace(tmp_name, target)
        if os.name == 'posix':
            try:
                os.chmod(target, 0o600)
            except OSError:
                pass
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _secret_account(source_id, origin):
    return f'{source_id}:{collect.digest(origin)}'


class MacKeychainStore:
    def __init__(self, service=SECRET_SERVICE):
        self.service = service

    def set(self, source_id, origin, token):
        if not TOKEN_RE.fullmatch(token):
            raise RemoteError('Bearer 令牌仅支持 1–512 位可见 ASCII 字符且不能包含空白')
        account = _secret_account(source_id, origin)
        hex_secret = token.encode('utf-8').hex()
        cmd_line = f'add-generic-password -U -s {self.service} -a {account} -X {hex_secret}\n'
        try:
            proc = subprocess.run(
                ['/usr/bin/security', '-i'],
                input=cmd_line,
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise RemoteError('无法将 Bearer 令牌写入系统钥匙串')
        if proc.returncode != 0 or self.get(source_id, origin) != token:
            raise RemoteError('无法将 Bearer 令牌写入系统钥匙串')

    def get(self, source_id, origin):
        account = _secret_account(source_id, origin)
        try:
            proc = subprocess.run(
                ['/usr/bin/security', 'find-generic-password', '-s', self.service, '-a', account, '-w'],
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0:
            return None
        return proc.stdout.strip()

    def delete(self, source_id, origin):
        account = _secret_account(source_id, origin)
        try:
            proc = subprocess.run(
                ['/usr/bin/security', 'delete-generic-password', '-s', self.service, '-a', account],
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return
        if proc.returncode not in (0, 44):
            return


class _DataBlob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi_protect(raw_bytes):
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    in_blob = _DataBlob(len(raw_bytes), in_buf)
    ent_blob = _DataBlob(len(_DPAPI_ENTROPY), ent_buf)
    out_blob = _DataBlob()
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob), None, ctypes.byref(ent_blob), None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob)
    ):
        raise RemoteError('无法使用 Windows DPAPI 加密 Bearer 令牌')
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(cipher_bytes):
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(cipher_bytes, len(cipher_bytes))
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    in_blob = _DataBlob(len(cipher_bytes), in_buf)
    ent_blob = _DataBlob(len(_DPAPI_ENTROPY), ent_buf)
    out_blob = _DataBlob()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, ctypes.byref(ent_blob), None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob)
    ):
        return None
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class _JsonSecretStoreBase:
    def __init__(self, db_dir):
        self.path = Path(db_dir) / 'remote_secrets.json'

    def _load(self):
        if not self.path.is_file():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data):
        _write_atomic_private(self.path, json.dumps(data, separators=(',', ':'), sort_keys=True))

    def delete(self, source_id, origin=None):
        data = self._load()
        entry = data.get(source_id)
        if not isinstance(entry, dict):
            return
        if origin is not None and entry.get('origin') != origin:
            return
        del data[source_id]
        self._save(data)


class WindowsDpapiStore(_JsonSecretStoreBase):
    def set(self, source_id, origin, token):
        if not TOKEN_RE.fullmatch(token):
            raise RemoteError('Bearer 令牌仅支持 1–512 位可见 ASCII 字符且不能包含空白')
        cipher = _dpapi_protect(token.encode('utf-8'))
        data = self._load()
        data[source_id] = {'origin': origin, 'dpapi': base64.b64encode(cipher).decode('ascii')}
        self._save(data)
        if self.get(source_id, origin) != token:
            raise RemoteError('无法验证已写入的 DPAPI 令牌')

    def get(self, source_id, origin):
        entry = self._load().get(source_id)
        if not isinstance(entry, dict) or entry.get('origin') != origin:
            return None
        raw_b64 = entry.get('dpapi')
        if not isinstance(raw_b64, str) or not raw_b64:
            return None
        try:
            plain = _dpapi_unprotect(base64.b64decode(raw_b64.encode('ascii')))
        except (ValueError, OSError):
            return None
        if plain is None:
            return None
        try:
            return plain.decode('utf-8')
        except UnicodeDecodeError:
            return None


class FileSecretStore(_JsonSecretStoreBase):
    def set(self, source_id, origin, token):
        if not TOKEN_RE.fullmatch(token):
            raise RemoteError('Bearer 令牌仅支持 1–512 位可见 ASCII 字符且不能包含空白')
        data = self._load()
        data[source_id] = {'origin': origin, 'token': token}
        self._save(data)
        if self.get(source_id, origin) != token:
            raise RemoteError('无法保存 Bearer 令牌')

    def get(self, source_id, origin):
        entry = self._load().get(source_id)
        if not isinstance(entry, dict) or entry.get('origin') != origin:
            return None
        val = entry.get('token')
        return val if isinstance(val, str) and val else None


class _MemorySecretStore:
    def __init__(self):
        self._data = {}

    def set(self, source_id, origin, token):
        if not TOKEN_RE.fullmatch(token):
            raise RemoteError('Bearer 令牌仅支持 1–512 位可见 ASCII 字符且不能包含空白')
        self._data[source_id] = (origin, token)

    def get(self, source_id, origin):
        item = self._data.get(source_id)
        if not item or item[0] != origin:
            return None
        return item[1]

    def delete(self, source_id, origin=None):
        item = self._data.get(source_id)
        if not item:
            return
        if origin is not None and item[0] != origin:
            return
        del self._data[source_id]


_MEM_STORE = _MemorySecretStore()


def _db_dir(db):
    try:
        rows = db.execute('pragma database_list').fetchall()
    except sqlite3.Error:
        return collect.ROOT
    for _, name, filename in rows:
        if name == 'main' and filename:
            return Path(filename).resolve().parent
    return None


def _secret_store(db):
    if _SECRET_STORE_OVERRIDE is not None:
        return _SECRET_STORE_OVERRIDE
    db_dir = _db_dir(db)
    if db_dir is None:
        return _MEM_STORE
    if os.environ.get('TOKENBAR_SECRET_BACKEND', '').strip().lower() == 'file':
        return FileSecretStore(db_dir)
    if sys.platform == 'darwin':
        return MacKeychainStore()
    if os.name == 'nt':
        return WindowsDpapiStore(db_dir)
    return FileSecretStore(db_dir)


def normalize_http_origin(raw_url):
    text = str(raw_url or '').strip()
    try:
        parsed = urlparse(text)
    except ValueError:
        raise RemoteError('请输入有效的 http:// 或 https:// 接口地址')
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise RemoteError('请输入有效的 http:// 或 https:// 接口地址')
    if parsed.username is not None or parsed.password is not None:
        raise RemoteError('接口地址不能包含用户名或密码')
    try:
        port = parsed.port
    except ValueError:
        raise RemoteError('接口地址端口无效')
    if port is None:
        port = 443 if parsed.scheme == 'https' else 80
    elif not (1 <= port <= 65535):
        raise RemoteError('接口地址端口无效')
    host = parsed.hostname.lower()
    host_fmt = f'[{host}]' if ':' in host else host
    return f'{parsed.scheme}://{host_fmt}:{port}'


def is_loopback_host(host):
    text = str(host or '').strip().lower()
    if not text:
        return False
    if text == 'localhost':
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def is_private_or_tailscale_host(host):
    if is_loopback_host(host):
        return True
    try:
        ip = ipaddress.ip_address(str(host or '').strip())
    except ValueError:
        return False
    if ip.version == 4:
        return bool(ip.is_private or ip in _TAILSCALE_NET or ip.is_link_local)
    return bool(ip.is_private or ip.is_link_local)


def enforce_http_transport_policy(url, has_token, allow_insecure_http):
    parsed = urlparse(str(url or '').strip())
    if parsed.scheme == 'https' or not has_token:
        return
    host = parsed.hostname or ''
    if is_loopback_host(host):
        return
    if is_private_or_tailscale_host(host):
        if allow_insecure_http:
            return
        raise RemoteError('内网/Tailscale 明文 HTTP 携带令牌需显式勾选「允许内网/Tailscale 明文 HTTP」，或改用 HTTPS / SSH')
    raise RemoteError('公网接口携带 Bearer 令牌时必须使用 HTTPS（或改用 SSH 拉取）')


def sanitize_http_url_display(raw_url):
    return collect.display_http_origin(raw_url)


def _migrate_legacy_tokens(db):
    rows = db.execute("select id, config from remote_sources where kind='http'").fetchall()
    if not rows:
        return
    store = _secret_store(db)
    for sid, raw_cfg in rows:
        try:
            cfg = json.loads(raw_cfg or '{}')
            if not isinstance(cfg, dict):
                continue
        except ValueError:
            continue
        legacy_token = cfg.get('token')
        if not isinstance(legacy_token, str) or not legacy_token.strip():
            if 'token' in cfg:
                cfg.pop('token', None)
                with db:
                    db.execute('update remote_sources set config=? where id=?', (json.dumps(cfg), sid))
            continue
        token = legacy_token.strip()
        try:
            origin = normalize_http_origin(cfg.get('url', ''))
            store.set(sid, origin, token)
            if store.get(sid, origin) != token:
                continue
        except RemoteError:
            continue
        cfg.pop('token', None)
        cfg['has_token'] = True
        cfg['token_origin'] = origin
        cfg['allow_insecure_http'] = bool(cfg.get('allow_insecure_http', False))
        with db:
            db.execute('update remote_sources set config=? where id=?', (json.dumps(cfg), sid))


def open_db(db_path=None):
    os.umask(0o077)
    target = Path(db_path) if db_path else (collect.ROOT / 'usage.sqlite')
    target.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(target, timeout=15)
    if os.name == 'posix':
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    collect.ensure_remote_schema(db)
    collect.migrate_legacy_gcp(db)
    _migrate_legacy_tokens(db)
    return db


def validate_name(value):
    name = str(value or '').strip()
    if not name or len(name) > 60:
        raise RemoteError('来源名称需为 1–60 个字符')
    return name


def validate_kind(value):
    kind = str(value or '').strip().lower()
    if kind not in VALID_KINDS:
        raise RemoteError('不支持的接入类型')
    return kind


def _resolve_http_config(payload, existing=None):
    existing = existing or {}
    raw_url = str(payload.get('url', existing.get('url', '')) or '').strip()
    new_origin = normalize_http_origin(raw_url)
    allow_insecure_http = bool(payload.get('allow_insecure_http', existing.get('allow_insecure_http', False)))
    keep_token = bool(payload.get('keep_token', True))
    clear_token = bool(payload.get('clear_token', False))
    raw_token = payload.get('token')
    old_has_token = bool(existing.get('has_token') or existing.get('token'))
    old_origin = existing.get('token_origin') or ''
    if not old_origin and existing.get('url'):
        try:
            old_origin = normalize_http_origin(existing['url'])
        except RemoteError:
            old_origin = ''

    new_token = None
    keep_existing = False
    if isinstance(raw_token, str) and raw_token != '':
        stripped = raw_token.strip()
        if not TOKEN_RE.fullmatch(stripped):
            raise RemoteError('Bearer 令牌仅支持 1–512 位可见 ASCII 字符且不能包含空白')
        new_token = stripped
        will_have_token = True
    elif clear_token:
        will_have_token = False
    elif keep_token and old_has_token:
        if old_origin != new_origin:
            raise RemoteError('目标地址已变更，为防止令牌泄露请重新输入令牌或勾选「清除已保存的令牌」')
        keep_existing = True
        will_have_token = True
    else:
        will_have_token = False

    enforce_http_transport_policy(raw_url, will_have_token, allow_insecure_http)
    config = {
        'url': raw_url,
        'has_token': will_have_token,
        'allow_insecure_http': allow_insecure_http,
    }
    if will_have_token:
        config['token_origin'] = new_origin
    return config, {
        'origin': new_origin,
        'old_origin': old_origin,
        'new_token': new_token,
        'keep_existing': keep_existing,
        'clear': clear_token or (not keep_existing and new_token is None),
    }


def validate_http_config(payload, existing=None):
    config, _ = _resolve_http_config(payload, existing=existing)
    return config


def validate_ssh_config(payload, existing=None):
    existing = existing or {}
    target = str(payload.get('target', existing.get('target', '')) or '').strip()
    if not target or target.startswith('-') or not SSH_TARGET_RE.fullmatch(target):
        raise RemoteError('SSH 目标格式无效（示例：user@server 或 ~/.ssh/config 别名）')
    if 'port' in payload:
        raw_port = payload.get('port')
    else:
        raw_port = existing.get('port')
        if raw_port == 0:
            raw_port = None
    if raw_port in ('', None):
        port = 0
    else:
        if isinstance(raw_port, bool):
            raise RemoteError('SSH 端口需为 1–65535 的整数')
        if isinstance(raw_port, int):
            port = raw_port
        elif isinstance(raw_port, str) and raw_port.strip().isdigit():
            port = int(raw_port.strip())
        else:
            raise RemoteError('SSH 端口需为 1–65535 的整数')
        if not (1 <= port <= 65535):
            raise RemoteError('SSH 端口需为 1–65535 的整数')
    python_bin = str(payload.get('python', existing.get('python', 'python3')) or 'python3').strip()
    if (
        not python_bin
        or len(python_bin) > 120
        or python_bin.startswith('-')
        or not SSH_PYTHON_RE.fullmatch(python_bin)
        or '..' in python_bin.split('/')
    ):
        raise RemoteError('远程 Python 命令格式无效')
    identity = str(payload.get('identity', existing.get('identity', '')) or '').strip()
    if identity.startswith('-') or any(ch in identity for ch in ('\n', '\r', '\x00')):
        raise RemoteError('私钥路径无效')
    config = {'target': target, 'port': port, 'python': python_bin}
    if identity:
        config['identity'] = identity
    return config


def validate_config(kind, payload, existing=None):
    if kind == 'http':
        return validate_http_config(payload, existing)
    if kind == 'ssh':
        return validate_ssh_config(payload, existing)
    return {}


def _hash_or_keep(value):
    text = str(value)
    return text if HEX16_RE.fullmatch(text) else collect.digest(text)


def _int_count(value):
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value >= MAX_COUNT:
        raise RemoteError('用量数据包含无效的 Token 计数')
    return value


def _timestamp(value):
    if isinstance(value, bool) or value is None:
        raise RemoteError('用量数据包含无效的时间戳')
    try:
        t = collect.stamp(value)
    except (ValueError, TypeError, OverflowError):
        raise RemoteError('用量数据包含无效的时间戳')
    if not (0 < t < MAX_TIME):
        raise RemoteError('用量数据包含越界的时间戳')
    return t


def parse_events(data):
    """Validate and normalize compact dict or friendly object-array payloads."""
    if not isinstance(data, dict):
        raise RemoteError('返回数据必须是 JSON 对象')
    schema = data.get('schema')
    if schema is not None and schema != SUPPORTED_SCHEMA:
        raise RemoteError('不支持的快照协议版本')
    events = data.get('events')
    if events is None:
        raise RemoteError('JSON 缺少 events 字段')
    if not isinstance(events, (dict, list)):
        raise RemoteError('events 字段必须是对象或数组')
    if len(events) > MAX_EVENTS:
        raise RemoteError(f'事件数量超过上限（最多 {MAX_EVENTS} 条）')
    dedup = {}

    def put(key, t, sid, model, i, o, r, w, app):
        app_slug = str(app or '').strip().lower()
        if not APP_RE.fullmatch(app_slug):
            raise RemoteError('无效的智能体标识')
        model_raw = str(model or 'unknown').strip()
        if not MODEL_RE.fullmatch(model_raw):
            raise RemoteError('无效的模型名称')
        norm_model = collect.normalize(model_raw)
        if not any((i, o, r, w)):
            return
        row = (key, t, sid, norm_model, i, o, r, w, app_slug)
        if key not in dedup or t >= dedup[key][1]:
            dedup[key] = row

    if isinstance(events, dict):
        for raw_key, vals in events.items():
            if len(str(raw_key)) > MAX_ID_LEN:
                raise RemoteError('事件 ID 长度超出上限')
            if not isinstance(vals, (list, tuple)) or len(vals) < 8:
                raise RemoteError('紧凑格式事件数组长度必须为 8')
            sid_text = str(vals[1]).strip() if vals[1] is not None else ''
            if len(sid_text) > MAX_ID_LEN:
                raise RemoteError('会话 ID 长度超出上限')
            t = _timestamp(vals[0])
            sid = _hash_or_keep(sid_text) if sid_text else ''
            model = vals[2]
            i, o, r, w = (_int_count(vals[idx]) for idx in (3, 4, 5, 6))
            app = vals[7]
            key = _hash_or_keep(raw_key)
            put(key, t, sid, model, i, o, r, w, app)
    elif isinstance(events, list):
        for idx, item in enumerate(events):
            if not isinstance(item, dict):
                raise RemoteError('对象数组格式中每项必须是 JSON 对象')
            app = item.get('agent') if item.get('agent') is not None else item.get('app')
            when = item.get('timestamp') if item.get('timestamp') is not None else item.get('t')
            sid_raw = item.get('session') if item.get('session') is not None else item.get('sid')
            sid_text = str(sid_raw).strip() if sid_raw is not None else ''
            if len(sid_text) > MAX_ID_LEN:
                raise RemoteError('会话 ID 长度超出上限')
            sid = _hash_or_keep(sid_text) if sid_text else ''
            t = _timestamp(when)
            raw_id = item.get('id')
            if raw_id is None or str(raw_id).strip() == '':
                raise RemoteError('对象数组格式事件缺少非空 id 字段')
            if len(str(raw_id)) > MAX_ID_LEN:
                raise RemoteError('事件 ID 长度超出上限')
            key = _hash_or_keep(raw_id)
            inp = item.get('input') if item.get('input') is not None else item.get('input_tokens', 0)
            out = item.get('output') if item.get('output') is not None else item.get('output_tokens', 0)
            cread = (
                item.get('cache_read')
                if item.get('cache_read') is not None
                else item.get('cache_read_tokens', 0)
            )
            cwrite = (
                item.get('cache_write')
                if item.get('cache_write') is not None
                else item.get('cache_write_tokens', 0)
            )
            put(
                key,
                t,
                sid,
                item.get('model') or 'unknown',
                _int_count(inp),
                _int_count(out),
                _int_count(cread),
                _int_count(cwrite),
                app,
            )
    else:
        raise RemoteError('events 字段必须是对象或数组')

    return list(dedup.values())


def merge_events(db, source_id, rows):
    if not rows:
        return 0
    payload = [(source_id, *row) for row in rows]
    db.executemany(
        """insert into remote_events(source_id,id,t,sid,model,i,o,r,w,app)
           values(?,?,?,?,?,?,?,?,?,?)
           on conflict(source_id,id) do update set
             t=excluded.t, sid=excluded.sid, model=excluded.model,
             i=excluded.i, o=excluded.o, r=excluded.r, w=excluded.w, app=excluded.app
           where excluded.t >= remote_events.t""",
        payload,
    )
    return len(rows)


def _decode_json(raw):
    try:
        return json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RemoteError('返回内容不是有效的 UTF-8 JSON')


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RemoteError('远程接口返回重定向，出于安全考虑已拒绝自动跳转，请填写最终地址')


def _read_http_body(resp, is_gzip):
    content_length = (resp.headers.get('Content-Length') or '').strip()
    if content_length:
        try:
            if int(content_length) > MAX_HTTP_BYTES:
                raise RemoteError('远程响应超过 64 MB 上限')
        except ValueError:
            pass
    wire_total = 0
    decomp = zlib.decompressobj(16 + zlib.MAX_WBITS) if is_gzip else None
    out_total = 0
    chunks = []
    while True:
        chunk = resp.read(_READ_CHUNK)
        if not chunk:
            break
        wire_total += len(chunk)
        if wire_total > MAX_HTTP_BYTES:
            raise RemoteError('远程响应超过 64 MB 上限')
        if decomp is not None:
            remaining = MAX_DECOMPRESSED_BYTES - out_total
            try:
                piece = decomp.decompress(chunk, remaining + 1)
            except zlib.error:
                raise RemoteError('gzip 响应解压失败')
            if len(piece) > remaining:
                raise RemoteError('远程响应解压后超过 64 MB 上限')
            out_total += len(piece)
            chunks.append(piece)
        else:
            out_total += len(chunk)
            if out_total > MAX_HTTP_BYTES:
                raise RemoteError('远程响应超过 64 MB 上限')
            chunks.append(chunk)
    if decomp is not None:
        if decomp.unconsumed_tail:
            raise RemoteError('远程响应解压后超过 64 MB 上限')
        remaining = MAX_DECOMPRESSED_BYTES - out_total
        try:
            tail = decomp.flush(remaining + 1)
        except zlib.error:
            raise RemoteError('gzip 响应不完整或已损坏')
        if len(tail) > remaining:
            raise RemoteError('远程响应解压后超过 64 MB 上限')
        if not decomp.eof:
            raise RemoteError('gzip 响应不完整或已损坏')
        if tail:
            chunks.append(tail)
    return b''.join(chunks)


def _friendly_url_error(reason):
    if isinstance(reason, ssl.SSLError):
        return 'TLS/SSL 证书校验失败'
    low = str(reason or '').lower()
    if isinstance(reason, TimeoutError) or 'timed out' in low:
        return 'HTTP 连接超时'
    if 'connection refused' in low:
        return 'HTTP 连接被拒绝'
    if 'name or service not known' in low or 'nodename nor servname' in low or 'getaddrinfo' in low:
        return '无法解析远程域名'
    return '无法连接到远程接口'


def fetch_http(config, timeout=15, token=None):
    normalize_http_origin(config.get('url', ''))
    resolved_token = token if token is not None else config.get('token')
    if resolved_token is not None and resolved_token != '':
        resolved_token = str(resolved_token).strip()
        if not TOKEN_RE.fullmatch(resolved_token):
            raise RemoteError('Bearer 令牌格式无效')
    else:
        resolved_token = ''
    enforce_http_transport_policy(
        config['url'],
        bool(resolved_token),
        bool(config.get('allow_insecure_http', False)),
    )
    headers = {
        'Accept': 'application/json',
        'Accept-Encoding': 'gzip',
        'User-Agent': 'TokenBar/1.0',
    }
    if resolved_token:
        headers['Authorization'] = 'Bearer ' + resolved_token
    req = Request(config['url'], headers=headers, method='GET')
    opener = build_opener(_NoRedirectHandler())
    try:
        with opener.open(req, timeout=timeout) as resp:
            encoding = (resp.headers.get('Content-Encoding') or '').lower()
            raw = _read_http_body(resp, 'gzip' in encoding)
            return _decode_json(raw)
    except RemoteError:
        raise
    except HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            raise RemoteError('远程接口返回重定向，出于安全考虑已拒绝自动跳转，请填写最终地址')
        if exc.code in (401, 403):
            raise RemoteError(f'鉴权失败（HTTP {exc.code}），请检查 Bearer 令牌')
        if exc.code == 404:
            raise RemoteError('接口路径不存在（HTTP 404）')
        if exc.code >= 500:
            raise RemoteError(f'远程服务异常（HTTP {exc.code}）')
        raise RemoteError(f'HTTP 请求失败（状态码 {exc.code}）')
    except ssl.SSLError:
        raise RemoteError('TLS/SSL 证书校验失败')
    except TimeoutError:
        raise RemoteError('HTTP 连接超时')
    except URLError as exc:
        raise RemoteError(_friendly_url_error(exc.reason))


def build_ssh_command(config):
    sanitized = dict(config or {})
    if sanitized.get('port') == 0:
        sanitized['port'] = None
    cfg = validate_ssh_config(sanitized, existing={})
    cmd = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'RequestTTY=no']
    port = cfg.get('port', 0)
    if port and port != 22:
        cmd.extend(['-p', str(port)])
    identity = cfg.get('identity') or ''
    if identity:
        cmd.extend(['-i', os.path.expanduser(identity)])
    python_bin = cfg.get('python') or 'python3'
    cmd.extend(['--', cfg['target'], f'{python_bin} -I -B -'])
    return cmd


def _friendly_ssh_error(stderr_text, returncode):
    low = (stderr_text or '').lower()
    if 'permission denied' in low or 'publickey' in low:
        return 'SSH 认证失败，请确认本机公钥已配置免密登录'
    if 'host key verification failed' in low or 'remote host identification' in low:
        return 'SSH 主机指纹校验失败，请先在终端完成 ssh 连接确认'
    if 'could not resolve hostname' in low or 'name or service not known' in low:
        return '无法解析 SSH 主机名'
    if 'connection refused' in low:
        return 'SSH 连接被拒绝，请检查端口与 sshd 服务'
    if 'timed out' in low or 'connection timed out' in low:
        return 'SSH 连接超时'
    if 'not found' in low or 'no such file' in low:
        return '远程未找到指定的 Python 命令'
    return f'SSH 执行失败（退出码 {returncode}），请在终端确认免密 SSH 与远程 Python 可用'


def fetch_ssh(config, timeout=25):
    if not AGENT_SCRIPT.is_file():
        raise RemoteError('缺少内置脚本 remote_agent.py')
    script_bytes = AGENT_SCRIPT.read_bytes()
    cmd = build_ssh_command(config)
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError:
        raise RemoteError('未找到系统 ssh 命令')
    except OSError:
        raise RemoteError('无法启动系统 ssh 命令')

    out_chunks = []
    err_chunks = []
    overflow = threading.Event()

    def write_stdin():
        try:
            if proc.stdin is not None:
                proc.stdin.write(script_bytes)
                proc.stdin.flush()
        except OSError:
            pass
        finally:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass

    def read_stdout():
        total = 0
        try:
            while proc.stdout is not None:
                chunk = proc.stdout.read(_READ_CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_SSH_STDOUT_BYTES:
                    overflow.set()
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    break
                out_chunks.append(chunk)
        except OSError:
            pass

    def read_stderr():
        total = 0
        try:
            while proc.stderr is not None:
                chunk = proc.stderr.read(_READ_CHUNK)
                if not chunk:
                    break
                if total < MAX_SSH_STDERR_BYTES:
                    take = min(len(chunk), MAX_SSH_STDERR_BYTES - total)
                    err_chunks.append(chunk[:take])
                    total += take
        except OSError:
            pass

    threads = [
        threading.Thread(target=write_stdin, daemon=True),
        threading.Thread(target=read_stdout, daemon=True),
        threading.Thread(target=read_stderr, daemon=True),
    ]
    for th in threads:
        th.start()

    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=3)
        except (subprocess.TimeoutExpired, OSError):
            pass
    for th in threads:
        th.join(timeout=2)
    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
    if overflow.is_set():
        raise RemoteError('SSH 响应超过 64 MB 上限')
    if timed_out:
        raise RemoteError('SSH 拉取超时')
    if proc.returncode != 0:
        err_text = b''.join(err_chunks).decode('utf-8', 'replace')
        raise RemoteError(_friendly_ssh_error(err_text, proc.returncode))
    return _decode_json(b''.join(out_chunks))


def fetch_source(kind, config, token=None):
    if kind == 'http':
        return fetch_http(config, token=token)
    if kind == 'ssh':
        return fetch_ssh(config)
    raise RemoteError('快照来源不支持在线同步，请使用导入功能')


def _get_source(db, source_id):
    row = db.execute(
        'select id, name, kind, config, enabled, auto_sync, last_sync, last_error, created_at, sort_order, config_version, last_attempt '
        'from remote_sources where id=?',
        (source_id,),
    ).fetchone()
    if not row:
        raise RemoteError('未找到指定的远程来源')
    try:
        cfg = json.loads(row[3] or '{}')
        if not isinstance(cfg, dict):
            cfg = {}
    except ValueError:
        cfg = {}
    return {
        'id': row[0],
        'name': row[1],
        'kind': row[2],
        'config': cfg,
        'enabled': bool(row[4]),
        'auto_sync': bool(row[5]),
        'last_sync': int(row[6] or 0),
        'last_error': row[7] or '',
        'created_at': int(row[8] or 0),
        'sort_order': int(row[9] or 0),
        'config_version': int(row[10] or 1),
        'last_attempt': int(row[11] or 0),
    }


def _find_meta(db, source_id):
    for item in collect.list_remote_sources(db):
        if item['id'] == source_id:
            return item
    raise RemoteError('未找到指定的远程来源')


def get_source_detail(db, source_id):
    meta = _find_meta(db, source_id)
    current = _get_source(db, source_id)
    cfg = current['config']
    if current['kind'] == 'http':
        meta['endpoint'] = str(cfg.get('url') or '')
    elif current['kind'] == 'ssh':
        meta['endpoint'] = str(cfg.get('target') or '')
        meta['python'] = str(cfg.get('python') or 'python3')
        meta['identity'] = str(cfg.get('identity') or '')
    return meta


def add_source(db, payload):
    name = validate_name(payload.get('name'))
    kind = validate_kind(payload.get('kind'))
    token_plan = None
    if kind == 'http':
        config, token_plan = _resolve_http_config(payload, existing={})
    else:
        config = validate_config(kind, payload, existing={})
    enabled = 1 if payload.get('enabled', True) else 0
    auto_sync = 1 if (kind != 'snapshot' and payload.get('auto_sync', True)) else 0
    now = int(time.time())
    source_id = 'remote-' + secrets.token_hex(4)
    while db.execute('select 1 from remote_sources where id=?', (source_id,)).fetchone():
        source_id = 'remote-' + secrets.token_hex(4)
    max_order = db.execute('select coalesce(max(sort_order), -1) from remote_sources').fetchone()[0]
    with db:
        db.execute(
            """insert into remote_sources
               (id,name,kind,config,enabled,auto_sync,last_sync,last_error,created_at,sort_order)
               values(?,?,?,?,?,?,?,?,?,?)""",
            (source_id, name, kind, json.dumps(config), enabled, auto_sync, 0, '', now, int(max_order) + 1),
        )
    if token_plan and token_plan['new_token'] is not None:
        store = _secret_store(db)
        try:
            store.set(source_id, token_plan['origin'], token_plan['new_token'])
        except Exception:
            with db:
                db.execute('delete from remote_sources where id=?', (source_id,))
            raise
    return _find_meta(db, source_id)


def update_source(db, source_id, payload):
    current = _get_source(db, source_id)
    name = validate_name(payload['name']) if 'name' in payload and payload['name'] is not None else current['name']
    enabled = (1 if payload['enabled'] else 0) if 'enabled' in payload else int(current['enabled'])
    kind = current['kind']
    if 'kind' in payload and payload['kind'] is not None and validate_kind(payload['kind']) != kind:
        raise RemoteError('暂不支持直接更改来源类型，请删除后重新添加')
    cfg_input = payload.get('config') if isinstance(payload.get('config'), dict) else payload
    token_plan = None
    if kind == 'http':
        config, token_plan = _resolve_http_config(cfg_input, existing=current['config'])
    else:
        config = validate_config(kind, cfg_input, existing=current['config'])
    if 'auto_sync' in payload:
        auto_sync = 1 if (kind != 'snapshot' and payload['auto_sync']) else 0
    else:
        auto_sync = 1 if (kind != 'snapshot' and current['auto_sync']) else 0
    if token_plan:
        store = _secret_store(db)
        if token_plan['new_token'] is not None:
            store.set(source_id, token_plan['origin'], token_plan['new_token'])
            if token_plan['old_origin'] and token_plan['old_origin'] != token_plan['origin']:
                store.delete(source_id, token_plan['old_origin'])
        elif token_plan['clear']:
            if token_plan['old_origin']:
                store.delete(source_id, token_plan['old_origin'])
            store.delete(source_id, token_plan['origin'])
    with db:
        db.execute(
            'update remote_sources set name=?, config=?, enabled=?, auto_sync=?, config_version=config_version+1 where id=?',
            (name, json.dumps(config), enabled, auto_sync, source_id),
        )
    return _find_meta(db, source_id)


def delete_source(db, source_id):
    current = _get_source(db, source_id)
    if current['kind'] == 'http':
        cfg = current['config']
        old_origin = cfg.get('token_origin') or ''
        if not old_origin and cfg.get('url'):
            try:
                old_origin = normalize_http_origin(cfg['url'])
            except RemoteError:
                old_origin = ''
        store = _secret_store(db)
        if old_origin:
            store.delete(source_id, old_origin)
        else:
            store.delete(source_id, None)
    with db:
        db.execute('delete from remote_events where source_id=?', (source_id,))
        db.execute('delete from remote_sources where id=?', (source_id,))
    return {'ok': True, 'id': source_id}


def _load_source_token(db, source_id, cfg):
    if not (cfg.get('has_token') or cfg.get('token')):
        return None
    origin = cfg.get('token_origin') or ''
    if not origin and cfg.get('url'):
        try:
            origin = normalize_http_origin(cfg['url'])
        except RemoteError:
            return None
    store = _secret_store(db)
    token = store.get(source_id, origin)
    if token is None:
        legacy = cfg.get('token')
        if isinstance(legacy, str) and legacy.strip():
            return legacy.strip()
        raise RemoteError('未在系统凭据库中找到已保存的 Bearer 令牌，请编辑来源重新填写')
    return token


def test_source(db, payload):
    kind = validate_kind(payload.get('kind'))
    existing = {}
    source_id = payload.get('source_id') or ''
    if source_id:
        existing = _get_source(db, source_id)['config']
    if kind == 'snapshot':
        return {'ok': False, 'error': '快照来源无需测试连接'}
    resolved_token = None
    if kind == 'http':
        config, token_plan = _resolve_http_config(payload, existing=existing)
        if token_plan['new_token'] is not None:
            resolved_token = token_plan['new_token']
        elif token_plan['keep_existing'] and source_id:
            resolved_token = _load_source_token(db, source_id, existing)
    else:
        config = validate_config(kind, payload, existing=existing)
    raw = fetch_source(kind, config, token=resolved_token)
    rows = parse_events(raw)
    agents = sorted({row[8] for row in rows})
    return {'ok': True, 'records': len(rows), 'agents': agents}


def _extract_export_warnings(raw):
    found = []
    seen = set()
    raw_warnings = raw.get('warnings')
    if isinstance(raw_warnings, list):
        for item in raw_warnings:
            slug = str(item or '').strip().lower()
            if APP_RE.fullmatch(slug) and slug not in seen:
                seen.add(slug)
                found.append(slug)
    raw_counts = raw.get('counts')
    if isinstance(raw_counts, dict):
        for key, val in raw_counts.items():
            if isinstance(key, str) and key.endswith('_invalid') and isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
                slug = key[:-len('_invalid')].strip().lower()
                if APP_RE.fullmatch(slug) and slug not in seen:
                    seen.add(slug)
                    found.append(slug)
    if raw.get('complete') is False and not found:
        found.append('remote')
    return sorted(found)


def sync_sources(db, source_id=None, due_only=False, min_interval=300):
    now = int(time.time())
    skipped = 0
    if source_id:
        target = _get_source(db, source_id)
        if target['kind'] == 'snapshot':
            raise RemoteError('快照来源不支持在线同步')
        if not target['enabled']:
            raise RemoteError('该来源已停用，请先启用后再同步')
        targets = [target]
    elif due_only:
        ids = [
            row[0]
            for row in db.execute(
                "select id from remote_sources where enabled=1 and auto_sync=1 and kind in ('http','ssh') order by sort_order, created_at"
            ).fetchall()
        ]
        all_candidates = [_get_source(db, sid) for sid in ids]
        targets = []
        for item in all_candidates:
            last_touch = max(item['last_sync'], item['last_attempt'])
            if (now - last_touch) >= int(min_interval):
                targets.append(item)
            else:
                skipped += 1
    else:
        ids = [
            row[0]
            for row in db.execute(
                "select id from remote_sources where enabled=1 and kind in ('http','ssh') order by sort_order, created_at"
            ).fetchall()
        ]
        skipped = int(db.execute(
            "select count(*) from remote_sources where enabled=0 and kind in ('http','ssh')"
        ).fetchone()[0] or 0)
        targets = [_get_source(db, sid) for sid in ids]

    synced = []
    errors = {}
    for item in targets:
        sid = item['id']
        expected_ver = item['config_version']
        attempt_ts = int(time.time())
        try:
            token = _load_source_token(db, sid, item['config']) if item['kind'] == 'http' else None
            raw = fetch_source(item['kind'], item['config'], token=token)
            rows = parse_events(raw)
            partial_warnings = _extract_export_warnings(raw)
            attempt_ts = int(time.time())
            with db:
                cur = db.execute('select config_version from remote_sources where id=?', (sid,)).fetchone()
                if cur is None or int(cur[0] or 1) != expected_ver:
                    continue
                merge_events(db, sid, rows)
                if partial_warnings:
                    msg = collect.PARTIAL_SYNC_PREFIX + '、'.join(partial_warnings)
                    db.execute('update remote_sources set last_attempt=?, last_error=? where id=?', (attempt_ts, msg, sid))
                    errors[sid] = msg
                else:
                    db.execute(
                        'update remote_sources set last_sync=?, last_attempt=?, last_error=? where id=?',
                        (attempt_ts, attempt_ts, '', sid),
                    )
                    synced.append(sid)
        except RemoteError as exc:
            msg = str(exc)
            errors[sid] = msg
            with db:
                cur = db.execute('select config_version from remote_sources where id=?', (sid,)).fetchone()
                if cur is not None and int(cur[0] or 1) == expected_ver:
                    db.execute('update remote_sources set last_attempt=?, last_error=? where id=?', (int(time.time()), msg, sid))
        except Exception:
            msg = '同步失败（内部错误）'
            errors[sid] = msg
            with db:
                cur = db.execute('select config_version from remote_sources where id=?', (sid,)).fetchone()
                if cur is not None and int(cur[0] or 1) == expected_ver:
                    db.execute('update remote_sources set last_attempt=?, last_error=? where id=?', (int(time.time()), msg, sid))

    return {
        'ok': True,
        'attempted': len(targets),
        'synced': synced,
        'skipped': skipped,
        'updated': bool(synced or errors),
        'errors': errors,
        'sources': collect.list_remote_sources(db),
    }


def _validate_device_rows(rows):
    if not isinstance(rows, list) or not rows or len(rows) > MAX_EVENTS:
        raise RemoteError('设备快照为空或记录数超出上限')
    for row in rows:
        if not isinstance(row, list) or len(row) != 9:
            raise RemoteError('设备快照记录格式无效')
        when, app, model, sid, *counts = row
        if isinstance(when, str):
            try:
                day = dt.date.fromisoformat(when)
                if day.isoformat() != when or not 1970 <= day.year < 2100:
                    raise ValueError
            except ValueError:
                raise RemoteError('设备快照日期无效')
        elif type(when) is not int or not 0 < when < MAX_TIME:
            raise RemoteError('设备快照时间戳无效')
        if not (isinstance(app, str) and APP_RE.fullmatch(app)
                and isinstance(model, str) and MODEL_RE.fullmatch(model)
                and isinstance(sid, str) and (not sid or HEX16_RE.fullmatch(sid))):
            raise RemoteError('设备快照包含无效的智能体、模型或会话标识')
        if any(type(n) is not int or not 0 <= n < MAX_COUNT for n in counts):
            raise RemoteError('设备快照计数无效')


def export_local(db):
    # The collector commits baseline and the already de-duplicated tail together.
    # Never forward imported sources, project labels, pricing or credentials.
    with db:
        db.execute("insert or ignore into meta values('device_id',?)", (secrets.token_hex(16),))
        device_id = db.execute("select value from meta where key='device_id'").fetchone()[0]
        generated = time.time_ns()
        try:
            saved = db.execute('select data from baseline where id=1').fetchone()
            rows = json.loads(saved[0])[0] if saved else []
            rows.extend(list(r) for r in db.execute('select t,app,model,sid,1,i,o,r,w from tail'))
        except (sqlite3.Error, ValueError, IndexError, AttributeError):
            raise RemoteError('本机用量缓存不可用，请先刷新看板')
    _validate_device_rows(rows)
    return dict(schema=DEVICE_SCHEMA, device_id=device_id, generated_at_ns=generated,
                complete=True, records=len(rows), rows=rows)


def _import_device(db, raw, source_id, name):
    device, generated, rows = raw.get('device_id'), raw.get('generated_at_ns'), raw.get('rows')
    _validate_device_rows(rows)
    if (not isinstance(device, str) or not re.fullmatch('[0-9a-f]{32}', device)
            or type(generated) is not int or not 0 < generated < MAX_TIME * 10**9
            or raw.get('complete') is not True or raw.get('records') != len(rows)):
        raise RemoteError('设备快照不完整或标识无效')
    data = json.dumps(rows, separators=(',', ':'))
    now = int(time.time())
    with db:
        db.execute('begin immediate')
        if db.execute("select 1 from meta where key='device_id' and value=?", (device,)).fetchone():
            raise RemoteError('不能导入本机的设备快照')
        previous = db.execute('select source_id,generated_at from remote_device_snapshots where device_id=?',
                              (device,)).fetchone()
        if source_id and (not previous or source_id != previous[0]):
            raise RemoteError('设备与目标来源不匹配，请单独导入')
        if previous:
            source_id, last = previous
            if generated < last:
                raise RemoteError('已有更新的设备快照')
            db.execute('update remote_sources set last_sync=?,last_error=? where id=?', (now, '', source_id))
        else:
            source_id = 'remote-' + secrets.token_hex(8)
            db.execute("""insert into remote_sources(id,name,kind,auto_sync,last_sync,created_at,sort_order)
                          select ?,?,'snapshot',0,?,?,coalesce(max(sort_order),-1)+1 from remote_sources""",
                       (source_id, validate_name(name or '设备快照'), now, now))
        db.execute('insert or replace into remote_device_snapshots values(?,?,?,?,?)',
                   (source_id, device, generated, len(rows), data))
    return dict(ok=True, source=_find_meta(db, source_id), imported=len(rows), total=len(rows))


def import_snapshot(db, raw_data, source_id=None, name=None):
    if isinstance(raw_data, dict) and raw_data.get('schema') == DEVICE_SCHEMA:
        return _import_device(db, raw_data, source_id, name)
    rows = parse_events(raw_data)
    if not rows:
        raise RemoteError('快照中没有可用的用量记录')
    now = int(time.time())
    if source_id:
        current = _get_source(db, source_id)
        if current['kind'] != 'snapshot':
            raise RemoteError('只能向离线快照类型的来源导入文件')
        if db.execute('select 1 from remote_device_snapshots where source_id=?', (source_id,)).fetchone():
            raise RemoteError('设备快照不能混入原始日志，请单独导入')
        target_id = source_id
        with db:
            imported = merge_events(db, target_id, rows)
            db.execute(
                'update remote_sources set last_sync=?, last_error=? where id=?',
                (now, '', target_id),
            )
    else:
        label = validate_name(name or '导入快照')
        source_id_new = 'remote-' + secrets.token_hex(4)
        while db.execute('select 1 from remote_sources where id=?', (source_id_new,)).fetchone():
            source_id_new = 'remote-' + secrets.token_hex(4)
        max_order = db.execute('select coalesce(max(sort_order), -1) from remote_sources').fetchone()[0]
        with db:
            db.execute(
                """insert into remote_sources
                   (id,name,kind,config,enabled,auto_sync,last_sync,last_error,created_at,sort_order,config_version)
                   values(?,?,?,?,?,?,?,?,?,?,1)""",
                (source_id_new, label, 'snapshot', '{}', 1, 0, now, '', now, int(max_order) + 1),
            )
            imported = merge_events(db, source_id_new, rows)
        target_id = source_id_new
    total = db.execute('select count(*) from remote_events where source_id=?', (target_id,)).fetchone()[0]
    return {
        'ok': True,
        'source': _find_meta(db, target_id),
        'imported': imported,
        'total': int(total),
    }


def _read_json_arg(arg, max_bytes=MAX_SNAPSHOT_BYTES):
    label = '输入数据' if max_bytes >= MAX_SNAPSHOT_BYTES else '配置 JSON'
    limit_mb = max_bytes // (1024 * 1024)
    limit_text = f'{limit_mb} MB' if limit_mb >= 1 else f'{max_bytes // 1024} KB'
    try:
        if arg == '-':
            raw = sys.stdin.buffer.read(max_bytes + 1)
        else:
            target = Path(arg).expanduser()
            with target.open('rb') as stream:
                st = os.fstat(stream.fileno())
                if not stat.S_ISREG(st.st_mode):
                    raise RemoteError('输入路径必须是普通文件')
                if st.st_size > max_bytes:
                    raise RemoteError(f'{label}超过 {limit_text} 上限')
                raw = stream.read(max_bytes + 1)
    except RemoteError:
        raise
    except OSError:
        raise RemoteError('无法读取输入文件')
    if len(raw) > max_bytes:
        raise RemoteError(f'{label}超过 {limit_text} 上限')
    return _decode_json(raw)


def _emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.stdout.flush()


def main(argv=None, db_path=None):
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    parser = argparse.ArgumentParser(description='Manage TokenBar remote usage sources.')
    sub = parser.add_subparsers(dest='cmd', required=True)

    sub.add_parser('list')
    sub.add_parser('export-local', help='Export this desktop’s cached local history only')

    p_get = sub.add_parser('get')
    p_get.add_argument('id')

    p_add = sub.add_parser('add')
    p_add.add_argument('--json', dest='json_src', required=True)

    p_upd = sub.add_parser('update')
    p_upd.add_argument('id')
    p_upd.add_argument('--json', dest='json_src', required=True)

    p_del = sub.add_parser('delete')
    p_del.add_argument('id')

    p_test = sub.add_parser('test')
    p_test.add_argument('--json', dest='json_src', required=True)

    p_sync = sub.add_parser('sync')
    p_sync.add_argument('id', nargs='?')
    p_sync.add_argument('--due-only', action='store_true')
    p_sync.add_argument('--min-interval', type=int, default=300)

    p_imp = sub.add_parser('import')
    p_imp.add_argument('--id', dest='source_id', default=None)
    p_imp.add_argument('--name', default=None)
    p_imp.add_argument('--file', dest='file_src', default='-')

    args = parser.parse_args(argv)
    db = open_db(db_path)
    try:
        if args.cmd == 'export-local':
            payload = json.dumps(export_local(db), separators=(',', ':'))
            if len(payload) > MAX_SNAPSHOT_BYTES:
                raise RemoteError('设备快照超过 64 MB 上限')
            sys.stdout.write(payload)
        elif args.cmd == 'list':
            _emit({'ok': True, 'sources': collect.list_remote_sources(db)})
        elif args.cmd == 'get':
            _emit({'ok': True, 'source': get_source_detail(db, args.id)})
        elif args.cmd == 'add':
            meta = add_source(db, _read_json_arg(args.json_src, max_bytes=MAX_CONFIG_JSON_BYTES))
            _emit({'ok': True, 'source': meta})
        elif args.cmd == 'update':
            meta = update_source(db, args.id, _read_json_arg(args.json_src, max_bytes=MAX_CONFIG_JSON_BYTES))
            _emit({'ok': True, 'source': meta})
        elif args.cmd == 'delete':
            _emit(delete_source(db, args.id))
        elif args.cmd == 'test':
            try:
                _emit(test_source(db, _read_json_arg(args.json_src, max_bytes=MAX_CONFIG_JSON_BYTES)))
            except RemoteError as exc:
                _emit({'ok': False, 'error': str(exc)})
            except Exception:
                _emit({'ok': False, 'error': '测试失败（内部错误）'})
        elif args.cmd == 'sync':
            _emit(sync_sources(db, source_id=args.id, due_only=args.due_only, min_interval=args.min_interval))
        elif args.cmd == 'import':
            raw = _read_json_arg(args.file_src, max_bytes=MAX_SNAPSHOT_BYTES)
            _emit(import_snapshot(db, raw, source_id=args.source_id, name=args.name))
        return 0
    except RemoteError as exc:
        _emit({'ok': False, 'error': str(exc)})
        return 1
    finally:
        db.close()


if __name__ == '__main__':
    raise SystemExit(main())
