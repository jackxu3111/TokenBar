"""Manage vendor-agnostic TokenBar remote sources (HTTP, SSH, and offline snapshots)."""
import argparse
import gzip
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import collect  # noqa: E402

HEX16_RE = re.compile(r'^[0-9a-f]{16}$')
APP_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,31}$')
MODEL_RE = re.compile(r'^[\w./:@+\-]{1,140}$')
SSH_TARGET_RE = re.compile(r'^[A-Za-z0-9._@:\[\]-]{1,200}$')
SSH_PYTHON_RE = re.compile(r'^[A-Za-z0-9._/+:\\-]{1,120}$')
VALID_KINDS = ('http', 'ssh', 'snapshot')
MAX_HTTP_BYTES = 64 * 1024 * 1024
MAX_COUNT = 2 ** 50
MAX_TIME = 4102444800
AGENT_SCRIPT = Path(__file__).resolve().parent / 'remote_agent.py'


class RemoteError(Exception):
    pass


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
    return db


def validate_name(value):
    name = str(value or '').strip()
    if not name or len(name) > 60:
        raise RemoteError('来源名称需为 1–60 个字符')
    return name


def validate_kind(value):
    kind = str(value or '').strip().lower()
    if kind not in VALID_KINDS:
        raise RemoteError('不支持的接入类型：' + kind)
    return kind


def validate_http_config(payload, existing=None):
    existing = existing or {}
    raw_url = str(payload.get('url', existing.get('url', '')) or '').strip()
    parsed = urlparse(raw_url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise RemoteError('请输入有效的 http:// 或 https:// 接口地址')
    keep_token = bool(payload.get('keep_token', True))
    clear_token = bool(payload.get('clear_token', False))
    raw_token = payload.get('token')
    if clear_token:
        token = ''
    elif isinstance(raw_token, str) and raw_token != '':
        token = raw_token.strip()
    elif keep_token:
        token = str(existing.get('token', '') or '')
    else:
        token = ''
    config = {'url': raw_url}
    if token:
        config['token'] = token
    return config


def validate_ssh_config(payload, existing=None):
    existing = existing or {}
    target = str(payload.get('target', existing.get('target', '')) or '').strip()
    if not target or target.startswith('-') or not SSH_TARGET_RE.fullmatch(target):
        raise RemoteError('SSH 目标格式无效（示例：user@server 或 ~/.ssh/config 别名）')
    raw_port = payload.get('port', existing.get('port', 22))
    if raw_port in ('', None):
        port = 22
    else:
        try:
            if isinstance(raw_port, bool):
                raise ValueError()
            port = int(raw_port)
        except (ValueError, TypeError):
            raise RemoteError('SSH 端口需为 1–65535 的整数')
    if not (1 <= port <= 65535):
        raise RemoteError('SSH 端口需为 1–65535 的整数')
    python_bin = str(payload.get('python', existing.get('python', 'python3')) or 'python3').strip()
    if not python_bin or python_bin.startswith('-') or not SSH_PYTHON_RE.fullmatch(python_bin):
        raise RemoteError('远程 Python 命令格式无效')
    identity = str(payload.get('identity', existing.get('identity', '')) or '').strip()
    if identity.startswith('-'):
        raise RemoteError('私钥路径不能以 - 开头')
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
    events = data.get('events')
    if events is None:
        raise RemoteError('JSON 缺少 events 字段')
    dedup = {}

    def put(key, t, sid, model, i, o, r, w, app):
        app_slug = str(app or '').strip().lower()
        if not APP_RE.fullmatch(app_slug):
            raise RemoteError('无效的智能体标识：' + str(app))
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
            if not isinstance(vals, (list, tuple)) or len(vals) < 8:
                raise RemoteError('紧凑格式事件数组长度必须为 8')
            t = _timestamp(vals[0])
            sid = _hash_or_keep(vals[1])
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
            sid = _hash_or_keep(sid_raw if sid_raw is not None else '')
            t = _timestamp(when)
            raw_id = item.get('id')
            if raw_id is None or raw_id == '':
                raw_id = f'{app}:{sid}:{t}:{idx}:{item.get("model", "")}'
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


def fetch_http(config, timeout=15):
    headers = {
        'Accept': 'application/json',
        'Accept-Encoding': 'gzip',
        'User-Agent': 'TokenBar/1.0',
    }
    token = config.get('token')
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = Request(config['url'], headers=headers, method='GET')
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read(MAX_HTTP_BYTES + 1)
            if len(raw) > MAX_HTTP_BYTES:
                raise RemoteError('远程响应超过 64 MB 上限')
            encoding = (resp.headers.get('Content-Encoding') or '').lower()
            if 'gzip' in encoding:
                try:
                    raw = gzip.decompress(raw)
                except OSError:
                    raise RemoteError('gzip 响应解压失败')
            return _decode_json(raw)
    except HTTPError as exc:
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
        reason = exc.reason
        if isinstance(reason, ssl.SSLError):
            raise RemoteError('TLS/SSL 证书校验失败')
        if isinstance(reason, TimeoutError) or 'timed out' in str(reason).lower():
            raise RemoteError('HTTP 连接超时')
        raise RemoteError('无法连接到远程接口：' + str(reason))


def build_ssh_command(config):
    cmd = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10']
    port = int(config.get('port', 22) or 22)
    if port != 22:
        cmd.extend(['-p', str(port)])
    identity = config.get('identity') or ''
    if identity:
        cmd.extend(['-i', os.path.expanduser(identity)])
    python_bin = config.get('python') or 'python3'
    cmd.extend(['--', config['target'], f'{python_bin} -'])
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
    msg = (stderr_text or '').strip().splitlines()
    tail = msg[-1][:140] if msg else f'退出码 {returncode}'
    return 'SSH 执行失败：' + tail


def fetch_ssh(config, timeout=25):
    if not AGENT_SCRIPT.is_file():
        raise RemoteError('缺少内置脚本 remote_agent.py')
    script_bytes = AGENT_SCRIPT.read_bytes()
    cmd = build_ssh_command(config)
    try:
        proc = subprocess.run(
            cmd,
            input=script_bytes,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        raise RemoteError('未找到系统 ssh 命令')
    except subprocess.TimeoutExpired:
        raise RemoteError('SSH 拉取超时')
    if proc.returncode != 0:
        raise RemoteError(_friendly_ssh_error(proc.stderr.decode('utf-8', 'replace'), proc.returncode))
    return _decode_json(proc.stdout)


def fetch_source(kind, config):
    if kind == 'http':
        return fetch_http(config)
    if kind == 'ssh':
        return fetch_ssh(config)
    raise RemoteError('快照来源不支持在线同步，请使用导入功能')


def _get_source(db, source_id):
    row = db.execute(
        'select id, name, kind, config, enabled, auto_sync, last_sync, last_error, created_at, sort_order '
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
    }


def _find_meta(db, source_id):
    for item in collect.list_remote_sources(db):
        if item['id'] == source_id:
            return item
    raise RemoteError('未找到指定的远程来源')


def add_source(db, payload):
    name = validate_name(payload.get('name'))
    kind = validate_kind(payload.get('kind'))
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
    return _find_meta(db, source_id)


def update_source(db, source_id, payload):
    current = _get_source(db, source_id)
    name = validate_name(payload['name']) if 'name' in payload and payload['name'] is not None else current['name']
    enabled = (1 if payload['enabled'] else 0) if 'enabled' in payload else int(current['enabled'])
    kind = current['kind']
    if 'kind' in payload and payload['kind'] is not None and validate_kind(payload['kind']) != kind:
        raise RemoteError('暂不支持直接更改来源类型，请删除后重新添加')
    cfg_input = payload.get('config') if isinstance(payload.get('config'), dict) else payload
    config = validate_config(kind, cfg_input, existing=current['config'])
    if 'auto_sync' in payload:
        auto_sync = 1 if (kind != 'snapshot' and payload['auto_sync']) else 0
    else:
        auto_sync = 1 if (kind != 'snapshot' and current['auto_sync']) else 0
    with db:
        db.execute(
            'update remote_sources set name=?, config=?, enabled=?, auto_sync=? where id=?',
            (name, json.dumps(config), enabled, auto_sync, source_id),
        )
    return _find_meta(db, source_id)


def delete_source(db, source_id):
    _get_source(db, source_id)
    with db:
        db.execute('delete from remote_events where source_id=?', (source_id,))
        db.execute('delete from remote_sources where id=?', (source_id,))
    return {'ok': True, 'id': source_id}


def test_source(db, payload):
    kind = validate_kind(payload.get('kind'))
    existing = {}
    source_id = payload.get('source_id') or ''
    if source_id:
        existing = _get_source(db, source_id)['config']
    config = validate_config(kind, payload, existing=existing)
    if kind == 'snapshot':
        return {'ok': False, 'error': '快照来源无需测试连接'}
    raw = fetch_source(kind, config)
    rows = parse_events(raw)
    agents = sorted({row[8] for row in rows})
    return {'ok': True, 'records': len(rows), 'agents': agents}


def sync_sources(db, source_id=None, due_only=False, min_interval=300):
    now = int(time.time())
    if source_id:
        targets = [_get_source(db, source_id)]
        if targets[0]['kind'] == 'snapshot':
            raise RemoteError('快照来源不支持在线同步')
    else:
        ids = [
            row[0]
            for row in db.execute(
                "select id from remote_sources where enabled=1 and auto_sync=1 and kind in ('http','ssh') order by sort_order, created_at"
            ).fetchall()
        ]
        targets = [_get_source(db, sid) for sid in ids]
        if due_only:
            targets = [item for item in targets if (now - item['last_sync']) >= int(min_interval)]

    synced = []
    errors = {}
    for item in targets:
        sid = item['id']
        try:
            raw = fetch_source(item['kind'], item['config'])
            rows = parse_events(raw)
            with db:
                merge_events(db, sid, rows)
                db.execute(
                    'update remote_sources set last_sync=?, last_error=? where id=?',
                    (int(time.time()), '', sid),
                )
            synced.append(sid)
        except RemoteError as exc:
            msg = str(exc)
            errors[sid] = msg
            with db:
                db.execute('update remote_sources set last_error=? where id=?', (msg, sid))
        except Exception as exc:
            msg = '同步失败：' + str(exc)[:120]
            errors[sid] = msg
            with db:
                db.execute('update remote_sources set last_error=? where id=?', (msg, sid))

    return {
        'ok': True,
        'synced': synced,
        'updated': bool(synced or errors),
        'errors': errors,
        'sources': collect.list_remote_sources(db),
    }


def import_snapshot(db, raw_data, source_id=None, name=None):
    rows = parse_events(raw_data)
    if not rows:
        raise RemoteError('快照中没有可用的用量记录')
    now = int(time.time())
    if source_id:
        _get_source(db, source_id)
        target_id = source_id
    else:
        label = validate_name(name or '导入快照')
        meta = add_source(db, {'name': label, 'kind': 'snapshot', 'enabled': True, 'auto_sync': False})
        target_id = meta['id']
    with db:
        imported = merge_events(db, target_id, rows)
        db.execute(
            'update remote_sources set last_sync=?, last_error=? where id=?',
            (now, '', target_id),
        )
    total = db.execute('select count(*) from remote_events where source_id=?', (target_id,)).fetchone()[0]
    return {
        'ok': True,
        'source': _find_meta(db, target_id),
        'imported': imported,
        'total': int(total),
    }


def _read_json_arg(arg):
    try:
        if arg == '-':
            raw = sys.stdin.buffer.read()
        else:
            raw = Path(arg).expanduser().read_bytes()
    except OSError as exc:
        raise RemoteError('无法读取输入文件：' + str(exc))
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
        if args.cmd == 'list':
            _emit({'ok': True, 'sources': collect.list_remote_sources(db)})
        elif args.cmd == 'add':
            meta = add_source(db, _read_json_arg(args.json_src))
            _emit({'ok': True, 'source': meta})
        elif args.cmd == 'update':
            meta = update_source(db, args.id, _read_json_arg(args.json_src))
            _emit({'ok': True, 'source': meta})
        elif args.cmd == 'delete':
            _emit(delete_source(db, args.id))
        elif args.cmd == 'test':
            try:
                _emit(test_source(db, _read_json_arg(args.json_src)))
            except RemoteError as exc:
                _emit({'ok': False, 'error': str(exc)})
            except Exception as exc:
                _emit({'ok': False, 'error': '测试失败：' + str(exc)[:140]})
        elif args.cmd == 'sync':
            _emit(sync_sources(db, source_id=args.id, due_only=args.due_only, min_interval=args.min_interval))
        elif args.cmd == 'import':
            raw = _read_json_arg(args.file_src)
            _emit(import_snapshot(db, raw, source_id=args.source_id, name=args.name))
        return 0
    except RemoteError as exc:
        _emit({'ok': False, 'error': str(exc)})
        return 1
    finally:
        db.close()


if __name__ == '__main__':
    raise SystemExit(main())
