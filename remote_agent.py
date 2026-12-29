"""Standalone TokenBar remote usage exporter & optional read-only HTTP server.

Python 3.9+ standard library only. Never emits prompts, responses, paths,
usernames, hostnames, or credentials — only pseudonymous hashes and token counts.
"""
import argparse
import collections
import datetime as dt
import gzip
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse

SCHEMA = 'tokenbar.remote.v1'
MODEL_RE = re.compile(r'^[\w./:@+\-]{1,140}$')
MAX_COUNT = 2 ** 50
MAX_TIME = 4102444800
CACHE_TTL = 15.0


def digest(value):
    return hashlib.sha256(str(value).encode('utf-8', 'replace')).hexdigest()[:16]


def stamp(value):
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, str):
        return int(dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp())
    if isinstance(value, (int, float)):
        num = float(value)
        return int(num / 1000.0 if num > 10 ** 11 else num)
    raise ValueError('invalid timestamp')


def valid_int(value):
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value >= MAX_COUNT:
        raise ValueError('invalid token count')
    return value


def readonly(path):
    return sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=2)


def parse_event(app, x, path):
    kind = x.get('type')
    when = x.get('timestamp')
    if app == 'gemini' and x.get('tokens'):
        u = x['tokens']
        read = int(u.get('cached', 0) or 0)
        return (
            when,
            path.stem,
            x['id'],
            x.get('model'),
            max(0, int(u['input'] or 0) - read),
            int(u['output'] or 0) + int(u.get('thoughts', 0) or 0),
            read,
            0,
        )
    if app == 'codex' and kind == 'token_usage_record':
        p = x['payload']
        u = p['usage']
        read = int(u.get('cached_input_tokens', 0) or 0)
        write = int(u.get('cache_write_input_tokens', 0) or 0)
        return (
            when,
            p['thread_id'],
            p.get('response_id') or when,
            p['model'],
            max(0, int(u['input_tokens'] or 0) - read - write),
            int(u['output_tokens'] or 0),
            read,
            write,
        )
    if app == 'agy' and kind == 'PLANNER_RESPONSE' and x.get('created_at'):
        sid = path.parents[4 if path.parent.name == 'transcript_full' else 2].name
        return (
            x['created_at'],
            sid,
            x['step_index'],
            x.get('model'),
            int(x.get('input_tokens', 0) or 0),
            int(x.get('output_tokens', 0) or 0),
            int(x.get('cache_read_tokens', 0) or 0),
            0,
        )
    if app == 'claude':
        if kind != 'assistant':
            return None
        msg = x.get('message') or {}
        if not isinstance(msg, dict) or not msg.get('usage'):
            return None
        if not msg.get('id') or msg.get('model') == '<synthetic>':
            return None
        u = msg['usage']
        read = int(u.get('cache_read_input_tokens', 0) or 0)
        write = int(u.get('cache_creation_input_tokens', 0) or 0)
        return (
            when,
            x.get('sessionId') or path.stem,
            msg['id'],
            msg.get('model'),
            max(0, int(u.get('input_tokens', 0) or 0)),
            int(u.get('output_tokens', 0) or 0),
            read,
            write,
        )
    if app in ('codebuddy', 'workbuddy'):
        msg = x.get('message') or {}
        if not isinstance(msg, dict) or not msg.get('usage'):
            return None
        u = msg['usage']
        meta = x.get('providerData') or {}
        read = int(u.get('cache_read_input_tokens', 0) or 0)
        write = int(u.get('cache_creation_input_tokens', 0) or 0)
        key = msg.get('id') or (
            str(meta.get('messageId')) + ':' + str(meta.get('stepSeq'))
            if meta.get('messageId')
            else x.get('id', when)
        )
        return (
            when,
            x.get('sessionId') or path.stem,
            key,
            msg.get('model') or meta.get('model'),
            max(0, int(u.get('input_tokens', 0) or 0) - read - write),
            int(u.get('output_tokens', 0) or 0),
            read,
            write,
        )
    if app == 'copilot' and kind == 'session.usage_record':
        u = x['data']['usage']
        read = int(u.get('cacheReadTokens', 0) or 0)
        write = int(u.get('cacheWriteTokens', 0) or 0)
        return (
            when,
            u['accounting']['sourceSessionId'],
            x['id'],
            u['model'],
            max(0, int(u['inputTokens'] or 0) - read - write),
            int(u['outputTokens'] or 0),
            read,
            write,
        )
    return None


def iter_files(home):
    patterns = (
        ('codex', '.codex/*sessions/*/*/*/*.jsonl'),
        ('codex', '.codex/*sessions/*.jsonl'),
        ('claude', '.claude/projects/**/*.jsonl'),
        ('codebuddy', '.codebuddy/projects/**/*.jsonl'),
        ('workbuddy', '.workbuddy-ai/projects/**/*.jsonl'),
        ('copilot', '.copilot/session-state/*/events.jsonl'),
        ('gemini', '.gemini/tmp/*/chats/session-*.jsonl'),
        ('grokbuild', '.grok/sessions/*/*/usage.json'),
    )
    for app, pattern in patterns:
        for path in sorted(home.glob(pattern)):
            if path.is_symlink() or not path.is_file():
                continue
            yield app, path
    agy_roots = [(home, '.gemini/antigravity*/brain/*')]
    extra_agy = os.environ.get('TOKENBAR_AGY_DIR')
    if extra_agy and Path(extra_agy).is_absolute():
        agy_roots.append((Path(extra_agy), '*/brain/*'))
    seen_paths = set()
    for root, pattern in agy_roots:
        if not root.exists():
            continue
        for folder in sorted(root.glob(pattern)):
            if folder.is_symlink():
                continue
            log_dir = folder / '.system_generated/logs'
            full = log_dir / 'transcript_full.jsonl'
            if full.is_file() and not full.is_symlink():
                key = str(full)
                if key not in seen_paths:
                    seen_paths.add(key)
                    yield 'agy', full
                continue
            for chunk in sorted(log_dir.glob('chunks/transcript_full/*.jsonl')):
                if chunk.is_symlink() or not chunk.is_file():
                    continue
                key = str(chunk)
                if key not in seen_paths:
                    seen_paths.add(key)
                    yield 'agy', chunk


def opencode_paths(home):
    candidates = [
        home / '.local/share/opencode/opencode.db',
        home / 'AppData/Roaming/opencode/opencode.db',
    ]
    seen = set()
    for path in candidates:
        if path.is_file() and not path.is_symlink():
            key = str(path)
            if key not in seen:
                seen.add(key)
                yield path


def export(home, since=0):
    home = Path(home)
    records = {}
    counts = collections.Counter()
    cutoff = max(0, int(since) - 300) if since else 0

    def record(app, when, session, key, model, inp, out, cache_read, cache_write):
        t = stamp(when)
        if t <= 0 or t >= MAX_TIME:
            raise ValueError('timestamp out of range')
        if cutoff and t < cutoff:
            return
        model_name = (model or 'unknown').strip()
        if not MODEL_RE.fullmatch(model_name):
            raise ValueError('invalid model')
        nums = [
            valid_int(inp),
            valid_int(out),
            valid_int(cache_read),
            valid_int(cache_write),
        ]
        if not any(nums):
            return
        event_id = digest(f'{app}:{session}:{key}')
        row = [t, digest(session), model_name, nums[0], nums[1], nums[2], nums[3], app]
        counts[app + '_fragments'] += 1
        if event_id not in records or t >= records[event_id][0]:
            records[event_id] = row

    for app, path in iter_files(home):
        counts[app + '_files'] += 1
        try:
            with path.open('rb') as stream:
                if app == 'grokbuild':
                    data = json.load(stream)
                    sid = data['sessionId']
                    for turn in data.get('turns') or []:
                        for model, u in (turn.get('modelUsage') or {}).items():
                            read = int(u.get('cachedReadTokens', 0) or 0)
                            record(
                                app,
                                turn['endedAt'],
                                sid,
                                str(turn['turnNumber']) + str(model),
                                model,
                                max(0, int(u['inputTokens'] or 0) - read),
                                int(u['outputTokens'] or 0),
                                read,
                                int(u.get('cacheCreationTokens', 0) or 0),
                            )
                else:
                    for line in stream:
                        if app == 'codex' and b'token_usage_record' not in line[:180]:
                            continue
                        if app == 'claude' and b'"usage"' not in line:
                            continue
                        if app == 'agy' and b'PLANNER_RESPONSE' not in line:
                            continue
                        if app == 'copilot' and b'session.usage_record' not in line:
                            continue
                        if app == 'gemini' and b'"tokens"' not in line:
                            continue
                        try:
                            payload = json.loads(line)
                            item = parse_event(app, payload, path)
                            if item:
                                record(app, *item)
                        except json.JSONDecodeError:
                            continue
                        except (KeyError, ValueError, TypeError, AttributeError):
                            counts[app + '_invalid'] += 1
        except (OSError, ValueError, KeyError, TypeError):
            counts[app + '_invalid'] += 1

    for oc_path in opencode_paths(home):
        counts['opencode_files'] += 1
        try:
            with readonly(oc_path) as db:
                sql = (
                    "select session_id,id,time_created,data from session_message "
                    "where type in ('assistant','compaction')"
                )
                params = ()
                if cutoff:
                    sql += " and time_created>=?"
                    params = (cutoff * 1000,)
                for sid, key, t, raw in db.execute(sql, params):
                    try:
                        x = json.loads(raw)
                        u = x.get('tokens')
                        if not isinstance(u, dict):
                            continue
                        cache = u.get('cache') or {}
                        record(
                            'opencode',
                            t,
                            sid,
                            key,
                            (x.get('model') or {}).get('id'),
                            int(u['input'] or 0),
                            int(u['output'] or 0) + int(u.get('reasoning', 0) or 0),
                            int(cache.get('read', 0) or 0),
                            int(cache.get('write', 0) or 0),
                        )
                    except (ValueError, KeyError, TypeError, AttributeError):
                        counts['opencode_invalid'] += 1
        except (sqlite3.Error, OSError):
            counts['opencode_invalid'] += 1

    counts['events'] = len(records)
    return {
        'schema': SCHEMA,
        'generated_at': int(time.time()),
        'counts': dict(counts),
        'events': records,
    }


def _filter_payload(payload, since):
    if not since:
        return payload
    cutoff = max(0, int(since) - 300)
    filtered = {k: v for k, v in payload['events'].items() if v[0] >= cutoff}
    counts = dict(payload['counts'])
    counts['events'] = len(filtered)
    return {
        'schema': payload['schema'],
        'generated_at': payload['generated_at'],
        'counts': counts,
        'events': filtered,
    }


class _ExportCache:
    def __init__(self, home, ttl=CACHE_TTL):
        self.home = Path(home)
        self.ttl = ttl
        self._lock = threading.Lock()
        self._at = 0.0
        self._data = None

    def get(self, since=0):
        now = time.monotonic()
        with self._lock:
            if self._data is None or (now - self._at) >= self.ttl:
                self._data = export(self.home, since=0)
                self._at = time.monotonic()
            snapshot = self._data
        return _filter_payload(snapshot, since)


def make_server(home, host='127.0.0.1', port=8765, token=''):
    cache = _ExportCache(home)
    expected_token = (token or '').strip()

    class Handler(BaseHTTPRequestHandler):
        server_version = 'TokenBarRemote/1.0'
        sys_version = ''

        def log_message(self, format, *args):
            return

        def _send_json(self, code, payload):
            raw = json.dumps(payload, separators=(',', ':')).encode('utf-8')
            use_gzip = 'gzip' in (self.headers.get('Accept-Encoding') or '').lower()
            body = gzip.compress(raw, compresslevel=5) if use_gzip and len(raw) > 512 else raw
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            if body is not raw:
                self.send_header('Content-Encoding', 'gzip')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self):
            if not expected_token:
                return True
            header = (self.headers.get('Authorization') or '').strip()
            if not header.lower().startswith('bearer '):
                return False
            supplied = header[7:].strip()
            return hmac.compare_digest(supplied, expected_token)

        def do_GET(self):
            if not self._authorized():
                self._send_json(401, {'ok': False, 'error': 'unauthorized'})
                return
            parsed = urlparse(self.path)
            path = parsed.path.rstrip('/') or '/'
            if path in ('/health', '/v1/health'):
                self._send_json(200, {'ok': True, 'schema': SCHEMA})
                return
            if path in ('/', '/usage', '/v1/usage'):
                params = parse_qs(parsed.query)
                since = 0
                raw_since = (params.get('since') or [''])[0].strip()
                if raw_since:
                    try:
                        since = max(0, int(raw_since))
                    except ValueError:
                        self._send_json(400, {'ok': False, 'error': 'invalid since'})
                        return
                try:
                    self._send_json(200, cache.get(since=since))
                except Exception:
                    self._send_json(500, {'ok': False, 'error': 'export failed'})
                return
            self._send_json(404, {'ok': False, 'error': 'not found'})

    class Server(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    return Server((host, int(port)), Handler)


def _default_home():
    env_home = os.environ.get('TOKENBAR_HOME')
    return Path(env_home).expanduser() if env_home else Path.home()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Export pseudonymous TokenBar usage or serve a read-only HTTP endpoint.'
    )
    parser.add_argument('--home', default=None, help='Home directory to scan (default: $TOKENBAR_HOME or ~)')
    parser.add_argument('--since', type=int, default=0, help='Only include events at or after Unix timestamp')
    parser.add_argument('--output', default='', help='Write snapshot JSON to file instead of stdout')
    parser.add_argument('--pretty', action='store_true', help='Pretty-print JSON output')
    parser.add_argument('--serve', action='store_true', help='Run a read-only HTTP server')
    parser.add_argument('--host', default='127.0.0.1', help='Bind host for --serve (default: 127.0.0.1)')
    parser.add_argument('--port', type=int, default=8765, help='Bind port for --serve (default: 8765)')
    parser.add_argument('--token', default=None, help='Bearer token for --serve (or "auto" to generate)')
    args = parser.parse_args(argv)

    home = Path(args.home).expanduser() if args.home else _default_home()

    if args.serve:
        token = args.token if args.token is not None else os.environ.get('TOKENBAR_TOKEN', '')
        if token == 'auto':
            token = secrets.token_urlsafe(24)
            print('TOKENBAR_TOKEN=' + token, file=sys.stderr, flush=True)
        if not token and args.host not in ('127.0.0.1', 'localhost', '::1'):
            print(
                'Warning: listening on non-loopback address without --token / TOKENBAR_TOKEN.',
                file=sys.stderr,
                flush=True,
            )
        server = make_server(home, host=args.host, port=args.port, token=token)
        actual_host, actual_port = server.server_address[:2]
        print(
            f'TokenBar remote agent serving http://{actual_host}:{actual_port}/v1/usage',
            file=sys.stderr,
            flush=True,
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0

    payload = export(home, since=args.since)
    text = json.dumps(payload, indent=2 if args.pretty else None, separators=None if args.pretty else (',', ':'))
    if args.output:
        out_path = Path(args.output).expanduser()
        out_path.write_text(text + '\n', encoding='utf-8')
    else:
        sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
