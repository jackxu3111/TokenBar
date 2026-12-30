"""Standalone TokenBar remote usage exporter & optional read-only HTTP server.

Python 3.9+ standard library only. Never emits prompts, responses, paths,
usernames, hostnames, or credentials — only pseudonymous hashes and token counts.
"""
import argparse
import collections
from contextlib import closing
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
TOKEN_RE = re.compile(r'^[\x21-\x7e]{1,512}$')
UUID_RE = re.compile(r'([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})$')
LINE_MARKERS = {
    'muse': (b'model_completed', b'runtime.session.metadata', b'run.model.configured',
             b'runtime.model_reconfigure.completed', b'runtime.session.route_facts'),
    'kimi': (b'StatusUpdate', b'usage.record'),
    'claude': (b'"usage"', b'\\u0075'),
    'qoder': (b'"usage"', b'\\u0075'),
    'codebuddy': (b'"usage"', b'\\u0075'),
    'workbuddy': (b'"usage"', b'\\u0075'),
    'agy': (b'PLANNER_RESPONSE', b'\\u0050'),
    'copilot': (b'session.usage_record', b'\\u0073'),
    'gemini': (b'"tokens"', b'\\u0074'),
    'codex': (b'session_meta', b'turn_context', b'token_usage_record', b'token_count', b'\\u00'),
}
MAX_COUNT = 10 ** 12
MAX_TIME = 4102444800
CACHE_TTL = 15.0


def _is_loopback_bind(host):
    return (host or '').strip().lower() in ('127.0.0.1', 'localhost', '::1')


def normalize(model):
    name = (model or 'unknown').lower().split('/')[-1]
    return re.sub(r'[-:]free$|@\d+k$', '', name)


def should_parse_jsonl_line(app, raw_line):
    stripped = raw_line.strip()
    if not stripped:
        return False
    if not (stripped.startswith(b'{') and stripped.endswith(b'}')):
        return True
    markers = LINE_MARKERS.get(app)
    if not markers:
        return True
    return any(m in stripped for m in markers)


def _validate_local_abs_path(raw):
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    normalized = text.replace('\\', '/')
    if normalized.startswith(('//', '/net/', '/Network/')) or not Path(text).is_absolute():
        return None
    return Path(text)


def _usage_four(u):
    if not isinstance(u, dict) or 'input_tokens' not in u or 'output_tokens' not in u:
        raise ValueError('invalid usage object')
    raw = (
        u['input_tokens'],
        u['output_tokens'],
        u.get('cached_input_tokens', 0) or 0,
        u.get('cache_write_input_tokens', 0) or 0,
    )
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 for v in raw):
        raise ValueError('invalid usage number')
    return tuple(int(v) for v in raw)


def _to_net_four(raw):
    return (max(0, raw[0] - raw[2] - raw[3]), raw[1], raw[2], raw[3]), raw[0] < raw[2] + raw[3]


def _sig_four(nums):
    return digest(f'{nums[0]}:{nums[1]}:{nums[2]}:{nums[3]}')


def verified_cache_counts(app, model, usage):
    """Subset with known input semantics. Never infer support from a model price."""
    if not isinstance(usage, dict) or not isinstance(model, str):
        return 0, 0
    inp, out = usage.get('input_tokens'), usage.get('output_tokens')
    if type(inp) is not int or type(out) is not int or min(inp, out) < 0:
        return 0, 0
    if app == 'codex' and re.match(r'^(gpt-[a-z0-9]|o[1-9](?:-|$))', model):
        if 'cache_read_input_tokens' in usage or 'cache_creation_input_tokens' in usage:
            return 0, 0
        read = usage.get('cached_input_tokens')
        write = usage.get('cache_write_input_tokens', 0)
        if type(read) is int and 0 < read <= inp and type(write) is int and write == 0:
            return read, 0
    if app == 'claude' and re.match(r'^claude-[a-z0-9]', model):
        if 'cached_input_tokens' in usage or 'cache_write_input_tokens' in usage:
            return 0, 0
        read = usage.get('cache_read_input_tokens', 0)
        write = usage.get('cache_creation_input_tokens', 0)
        if type(read) is not int or read < 0:
            read = 0
        # A combined write count alone cannot distinguish 5-minute from 1-hour writes.
        tiers = usage.get('cache_creation')
        if type(write) is not int or write <= 0 or not isinstance(tiers, dict):
            return read, 0
        short = tiers.get('ephemeral_5m_input_tokens', 0)
        long = tiers.get('ephemeral_1h_input_tokens', 0)
        if type(short) is not int or type(long) is not int or min(short, long) < 0 or short + long != write:
            return read, 0
        return read, short
    return 0, 0


def record_cache_check(checks, key, ts, app, model, usage):
    # Equal-timestamp replacements follow the ledger's last-writer rule.
    counts = verified_cache_counts(app, model, usage)
    if any(counts):
        checks[key, ts] = counts
    else:
        checks.pop((key, ts), None)


def parse_codex_lines(lines, path, file_id, cut_ts, existing_legacy_by_sid=None, normalize_fn=None,
                      inclusive_cut=False, cache_checks=None):
    norm = normalize if normalize_fn is None else normalize_fn
    existing_legacy_by_sid = existing_legacy_by_sid or {}
    match = UUID_RE.search(path.stem)
    session_id = match[1] if match else path.stem
    is_forked = False
    turn_models = {}
    current_turn_id = ''
    last_model = None
    prev_total = None
    reset_gen = 0
    turn_seq = {}
    bad_count = 0
    new_events = []
    legacy_events = []
    no_resp_counts = {}

    for line_idx, raw_line in enumerate(lines):
        if not should_parse_jsonl_line('codex', raw_line):
            continue
        try:
            obj = json.loads(raw_line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            bad_count += 1
            continue
        if not isinstance(obj, dict):
            bad_count += 1
            continue
        kind = obj.get('type')
        if kind == 'session_meta':
            pl = obj.get('payload')
            if isinstance(pl, dict):
                new_sid = pl.get('id') or pl.get('thread_id')
                if new_sid and str(new_sid) != session_id:
                    session_id = str(new_sid)
                    is_forked = False
                    turn_models = {}
                    current_turn_id = ''
                    last_model = None
                    prev_total = None
                    reset_gen = 0
                    turn_seq = {}
                if pl.get('forked_from_id'):
                    is_forked = True
        elif kind == 'turn_context':
            pl = obj.get('payload')
            if isinstance(pl, dict):
                tid = pl.get('turn_id') or ''
                m_name = pl.get('model')
                if tid:
                    current_turn_id = str(tid)
                if m_name:
                    last_model = str(m_name)
                    if tid:
                        turn_models[str(tid)] = str(m_name)
        elif kind == 'token_usage_record':
            try:
                p = obj['payload']
                when = obj['timestamp']
                ts = stamp(when)
                sid = str(p.get('thread_id') or p.get('session_id') or session_id)
                tid = str(p.get('turn_id') or '')
                model = p.get('model')
                if not model:
                    if tid:
                        if tid in turn_models:
                            model = turn_models[tid]
                        else:
                            model = 'unknown'
                            bad_count += 1
                    elif last_model:
                        model = last_model
                    else:
                        model = 'unknown'
                        bad_count += 1
                raw_four = _usage_four(p['usage'])
                nums, overflow = _to_net_four(raw_four)
                if overflow:
                    bad_count += 1
                resp_id = p.get('response_id')
                if resp_id:
                    key = str(resp_id)
                else:
                    base_k = (sid, str(when))
                    dup = no_resp_counts.get(base_k, 0)
                    no_resp_counts[base_k] = dup + 1
                    key = str(when) if dup == 0 else f'{when}#{dup}'
                tail_id = digest(f'codex:{sid}:{key}')
                normalized = norm(model)
                if cache_checks is not None and ts > cut_ts and any(nums):
                    record_cache_check(cache_checks, tail_id, ts, 'codex', normalized, p['usage'])
                new_events.append(dict(
                    tail_id=tail_id, ts=ts, sid=sid, sid_digest=digest(sid),
                    model=normalized, nums=nums, tid=tid, sig=_sig_four(nums), idx=line_idx,
                ))
            except (KeyError, ValueError, TypeError, AttributeError):
                bad_count += 1
        elif kind == 'event_msg':
            pl = obj.get('payload')
            if isinstance(pl, dict) and pl.get('type') == 'token_count':
                info = pl.get('info')
                if info is None:
                    continue
                try:
                    if not isinstance(info, dict):
                        raise ValueError('invalid info object')
                    when = obj['timestamp']
                    ts = stamp(when)
                    cur_tot = _usage_four(info['total_token_usage'])
                    last_four = None
                    if isinstance(info.get('last_token_usage'), dict):
                        try:
                            last_four = _usage_four(info['last_token_usage'])
                        except (KeyError, ValueError, TypeError, AttributeError):
                            last_four = None
                    if prev_total is None:
                        inherited = is_forked or (
                            last_four is not None and any(c > l for c, l in zip(cur_tot, last_four))
                        )
                        if inherited:
                            if (last_four is not None and any(last_four)
                                    and last_four[0] >= last_four[2] + last_four[3]):
                                delta_raw = last_four
                            else:
                                delta_raw = None
                        else:
                            delta_raw = cur_tot
                        prev_total = cur_tot
                    elif cur_tot == prev_total:
                        continue
                    elif any(c < p_val for c, p_val in zip(cur_tot, prev_total)):
                        reset_gen += 1
                        if (last_four is not None and any(last_four)
                                and all(l <= c for l, c in zip(last_four, cur_tot))
                                and last_four[0] >= last_four[2] + last_four[3]):
                            delta_raw = last_four
                        elif not is_forked and cur_tot[0] >= cur_tot[2] + cur_tot[3]:
                            delta_raw = cur_tot
                        else:
                            delta_raw = None
                            bad_count += 1
                        prev_total = cur_tot
                    else:
                        delta_raw = tuple(c - p_val for c, p_val in zip(cur_tot, prev_total))
                        prev_total = cur_tot
                    if delta_raw is None or not any(delta_raw):
                        continue
                    nums, overflow = _to_net_four(delta_raw)
                    if overflow:
                        bad_count += 1
                        if (last_four is not None and any(last_four)
                                and last_four[0] >= last_four[2] + last_four[3]):
                            nums, _ = _to_net_four(last_four)
                    last_net_sig = (
                        _sig_four(_to_net_four(last_four)[0])
                        if (last_four is not None and any(last_four)) else ''
                    )
                    tid = current_turn_id
                    model = turn_models.get(tid) if tid else last_model
                    if not model:
                        if not tid and last_model:
                            model = last_model
                        else:
                            model = 'unknown'
                            bad_count += 1
                    seq = turn_seq.get(tid, 0) + 1
                    turn_seq[tid] = seq
                    legacy_key = f'legacy:r{reset_gen}:{cur_tot[0]}:{cur_tot[1]}:{cur_tot[2]}:{cur_tot[3]}'
                    tail_id = digest(f'codex:{session_id}:{legacy_key}')
                    legacy_events.append(dict(
                        tail_id=tail_id, ts=ts, sid=session_id, sid_digest=digest(session_id),
                        model=norm(model), nums=nums, tid=tid, seq=seq,
                        sig=_sig_four(nums), last_sig=last_net_sig, idx=line_idx,
                    ))
                except (KeyError, ValueError, TypeError, AttributeError):
                    bad_count += 1

    new_by_sid = collections.defaultdict(list)
    legacy_by_sid = collections.defaultdict(list)
    for e in new_events:
        new_by_sid[e['sid_digest']].append(e)
    for e in legacy_events:
        legacy_by_sid[e['sid_digest']].append(e)

    tail_rows = []
    legacy_add = []
    legacy_del = set()

    def consume_turn(pool_turn, pool_sig, sig):
        pool_sig[sig] -= 1
        for k in list(pool_turn):
            if k[1] == sig and pool_turn[k] > 0:
                pool_turn[k] -= 1
                break

    def in_range(ts):
        if inclusive_cut:
            return cut_ts == 0 or ts >= cut_ts
        return ts > cut_ts

    for sid_d in set(new_by_sid) | set(legacy_by_sid):
        ne = new_by_sid.get(sid_d, [])
        le = legacy_by_sid.get(sid_d, [])
        for e in ne:
            if in_range(e['ts']) and any(e['nums']):
                tail_rows.append((e['tail_id'], e['ts'], 'codex', e['model'], sid_d, *e['nums']))
        pool_turn = collections.Counter((e['tid'], e['sig']) for e in ne)
        pool_sig = collections.Counter(e['sig'] for e in ne)
        ne_has_tid = any(x['tid'] for x in ne)
        first_new_idx = min((e['idx'] for e in ne), default=None)
        for e in le:
            matched = False
            if pool_turn[(e['tid'], e['sig'])] > 0:
                pool_turn[(e['tid'], e['sig'])] -= 1
                pool_sig[e['sig']] -= 1
                matched = True
            elif e['last_sig'] and pool_turn[(e['tid'], e['last_sig'])] > 0:
                pool_turn[(e['tid'], e['last_sig'])] -= 1
                pool_sig[e['last_sig']] -= 1
                matched = True
            elif (not e['tid'] or not ne_has_tid) and pool_sig[e['sig']] > 0:
                consume_turn(pool_turn, pool_sig, e['sig'])
                matched = True
            elif e['last_sig'] and (not e['tid'] or not ne_has_tid) and pool_sig[e['last_sig']] > 0:
                consume_turn(pool_turn, pool_sig, e['last_sig'])
                matched = True
            if matched:
                legacy_del.add(e['tail_id'])
            elif first_new_idx is None or e['idx'] < first_new_idx:
                if in_range(e['ts']) and any(e['nums']):
                    tail_rows.append((e['tail_id'], e['ts'], 'codex', e['model'], sid_d, *e['nums']))
                    legacy_add.append((e['tail_id'], sid_d, file_id, digest(e['tid']) if e['tid'] else '', e['seq'], e['sig']))
            else:
                bad_count += 1

        db_pool_turn = collections.Counter((digest(e['tid']) if e['tid'] else '', e['sig']) for e in ne)
        db_pool_sig = collections.Counter(e['sig'] for e in ne)
        for old_tid, old_turn_hash, _old_seq, old_sig in existing_legacy_by_sid.get(sid_d, ()):
            if old_tid in legacy_del:
                continue
            if db_pool_turn[(old_turn_hash, old_sig)] > 0:
                db_pool_turn[(old_turn_hash, old_sig)] -= 1
                db_pool_sig[old_sig] -= 1
                legacy_del.add(old_tid)
            elif not old_turn_hash and db_pool_sig[old_sig] > 0:
                consume_turn(db_pool_turn, db_pool_sig, old_sig)
                legacy_del.add(old_tid)

    return tail_rows, legacy_add, sorted(legacy_del), bad_count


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


USAGE_DATABASES = {
    'zcode': ('.zcode/cli/db/db.sqlite', """
        select session_id,id,completed_at,model_id,input_tokens,output_tokens,reasoning_tokens,
               cache_read_input_tokens,cache_creation_input_tokens,computed_total_tokens
        from model_usage where status='completed' and completed_at>=?"""),
    'minimax-code': ('.minimax/v2/sqlite/runtime-state.sqlite', """
        select session_id,id,ts,model,input_tokens,output_tokens,reasoning_tokens,
               cache_read_tokens,cache_write_tokens,null from local_runtime_token_usage where ts>=?"""),
}


def usage_databases(home):
    for app, (relative, sql) in USAGE_DATABASES.items():
        path = home / relative
        if path.is_file() and not path.is_symlink():
            yield app, path, sql


def database_event(app, row):
    sid, key, when, model, *counts, total = row
    inp, out, reasoning, read, write = map(valid_int, counts)
    if app == 'minimax-code':
        # MiniMax Code stores the Pi usage fields separately.
        out = valid_int(out + reasoning)
    elif total:
        # ZCode versions may fold reasoning into output. Use the recorded total.
        if total == inp + out + reasoning + read + write:
            out = valid_int(out + reasoning)
        elif total != inp + out + read + write:
            raise ValueError('inconsistent ZCode total')
    if not isinstance(sid, str) or not sid or key is None or not 0 < stamp(when) < MAX_TIME:
        raise ValueError('invalid usage row')
    return when, sid, key, model, inp, out, read, write


PI_AGENTS = ('pi', 'omp', 'openclaw')
SESSION_LOGS = (
    ('pi', '.pi/agent/sessions/**/*.jsonl'),
    ('omp', '.omp/agent/sessions/**/*.jsonl'),
    ('openclaw', '.openclaw/agents/*/sessions/*.jsonl'),
    ('muse', '.local/share/muse/sessions/????/??/??/*/**/session.jsonl'),
    ('mistral-vibe', '.vibe/logs/session/*/meta.json'),
    ('mistral-vibe', '.vibe/logs/session/*/agents/*/meta.json'),
    ('mistral-vibe', '.vibe/logs/session/unified/*/listing-summary.json'),
    ('kimi', '.kimi/sessions/*/*/wire.jsonl'),
    ('kimi', '.kimi-code/sessions/*/*/agents/*/wire.jsonl'),
)
SESSION_APPS = {app for app, _ in SESSION_LOGS}


def muse_records(obj):
    if not isinstance(obj.get('children'), list):
        yield obj
        return
    for child in obj['children']:
        if not isinstance(child, dict):
            continue
        item = child.get('record_json')
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except ValueError:
                continue
        if isinstance(item, dict):
            yield item


def vibe_summary(obj):
    if 'entry' in obj:
        entry = obj['entry']
        session = entry['session']
        meta = entry['metadata']
        usage = session.get('tokenUsage') or {}
        return (session['id'], session['updatedAt'], meta.get('active_model'), meta.get('cwd'),
                usage.get('inputTokens'), usage.get('outputTokens'), usage.get('cachedInputTokens'))
    usage = obj.get('stats') or {}
    config = obj.get('config') or {}
    return (obj['session_id'], obj.get('end_time') or obj.get('start_time'), config.get('active_model'),
            (obj.get('environment') or {}).get('working_directory'), usage.get('session_prompt_tokens'),
            usage.get('session_completion_tokens'), usage.get('session_cached_tokens'))


def muse_session(path):
    folder = path.parent
    while folder.parent.name == 'subagent':
        folder = folder.parent.parent
    return folder.name


def kimi_event(obj, path):
    msg = obj.get('message') or {}
    if msg.get('type') == 'StatusUpdate':
        payload = msg['payload']
        usage = payload.get('token_usage')
        if not usage:
            return None
        fields = ('input_other', 'output', 'input_cache_read', 'input_cache_creation')
        key = payload.get('message_id') or obj['timestamp']
        return (obj['timestamp'], path.parent.name, key, payload.get('model'),
                *(valid_int(usage.get(k)) for k in fields))
    if obj.get('type') == 'usage.record' and obj.get('usageScope') == 'turn':
        usage = obj['usage']
        fields = ('inputOther', 'output', 'inputCacheRead', 'inputCacheCreation')
        key = (path.parent.name, obj.get('turnId') or obj['time'])
        return (obj['time'], path.parents[2].name, key, obj.get('model'),
                *(valid_int(usage.get(k)) for k in fields))
    return None


def session_events(app, path, raw):
    """Yield one usage event at a time, retaining context only within this log."""
    if app == 'mistral-vibe':
        sid, when, model, _, inp, out, read = vibe_summary(json.loads(raw))
        inp, out, read = map(valid_int, (inp, out, read))
        if read > inp:
            raise ValueError('invalid cached input')
        if sid and (inp or out):
            # The snapshot is cumulative. Replace the previous value for this session.
            yield when, sid, 'summary', model, inp - read, out, read, 0
        return
    sid = path.stem if app in PI_AGENTS else path.parent.name
    if app == 'muse':
        sid = muse_session(path)
    model = None
    for line in raw.splitlines(keepends=True):
        if not should_parse_jsonl_line(app, line):
            continue
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            if line.endswith((b'\r', b'\n')):
                yield None
            continue
        try:
            if not isinstance(obj, dict):
                continue
            if app in PI_AGENTS:
                if obj.get('type') == 'session':
                    sid = obj.get('id') or sid
                    continue
                msg = obj.get('message') or {}
                if obj.get('type') != 'message' or msg.get('role') != 'assistant' or not msg.get('usage'):
                    continue
                usage = msg['usage']
                when = obj.get('timestamp') or msg.get('timestamp')
                key = obj.get('id') or msg.get('id') or when
                yield (when, sid, key, msg.get('model'),
                       *(valid_int(usage.get(k)) for k in ('input', 'output', 'cacheRead', 'cacheWrite')))
            elif app == 'kimi':
                item = kimi_event(obj, path)
                if item:
                    yield item
            elif app == 'muse':
                for entry in muse_records(obj):
                    payload = entry.get('payload') or {}
                    info = payload.get('record') or {}
                    kind = entry.get('payload_type')
                    if kind in ('runtime.session.metadata', 'run.model.configured'):
                        model = info.get('model_id') or model
                    elif kind == 'runtime.model_reconfigure.completed':
                        model = (info.get('effective') or {}).get('model_id') or model
                    event = payload.get('event') or {}
                    if kind != 'runtime.session' or event.get('kind') != 'model_completed':
                        continue
                    usage = event.get('usage') or {}
                    inp = valid_int(usage.get('input_tokens'))
                    out = valid_int(usage.get('output_tokens'))
                    read = min(inp, valid_int(usage.get('cached_tokens') or usage.get('cache_read_tokens')))
                    micros = entry['recorded_at']
                    key = (micros, inp, out, read)
                    yield micros // 1000000, sid, key, event.get('model') or model, inp - read, out, read, 0
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            yield None


def read_session(app, path, raw, record):
    errors = 0
    for item in session_events(app, path, raw):
        try:
            if not item:
                raise ValueError('invalid session event')
            when, sid, key, model, *counts = item
            if not isinstance(sid, str) or not sid or not key or not 0 < stamp(when) < MAX_TIME:
                raise ValueError('invalid session event')
            record(app, when, sid, key, model, *counts)
        except (ValueError, TypeError, AttributeError, OverflowError, OSError):
            errors += 1
    return errors


def event_id(app, session, key):
    # A Muse fork replays the original completion with its original microsecond timestamp.
    if app == 'muse':
        return digest(f'muse:{key}')
    return digest(f'{app}:{session}:{key}')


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
    if app in ('claude', 'qoder'):
        if kind != 'assistant':
            return None
        msg = x.get('message') or {}
        if not isinstance(msg, dict) or not msg.get('usage') or msg.get('model') == '<synthetic>':
            return None
        key = msg.get('id')
        u = msg['usage']
        if app == 'qoder':
            # Streamed fragments share the message ID. Credits are not token counts.
            key = key or u.get('request_id') or x.get('uuid')
            counts = tuple(valid_int(u.get(field)) for field in (
                'input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
            if not key or not any(counts):
                return None
            return when, x.get('sessionId') or path.stem, key, msg.get('model'), *counts
        if not key:
            return None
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


LOG_PATTERNS = SESSION_LOGS + (
    ('codex', '.codex/*sessions/**/*.jsonl'),
    ('claude', '.claude/projects/**/*.jsonl'),
    ('codebuddy', '.codebuddy/projects/**/*.jsonl'),
    ('workbuddy', '.workbuddy-ai/projects/**/*.jsonl'),
    ('qoder', '.qoder/projects/**/*.jsonl'),
    ('qoder', '.qoder-cn/projects/**/*.jsonl'),
    ('copilot', '.copilot/session-state/*/events.jsonl'),
    ('gemini', '.gemini/tmp/*/chats/session-*.jsonl'),
    ('grokbuild', '.grok/sessions/*/*/usage.json'),
)


def iter_files(home):
    seen_paths = set()
    for app, pattern in LOG_PATTERNS:
        for path in sorted(home.glob(pattern)):
            if path.is_symlink() or not path.is_file():
                continue
            key = (app, str(path))
            if key not in seen_paths:
                seen_paths.add(key)
                yield app, path
    agy_roots = [(home, '.gemini/antigravity*/brain/*')]
    extra_agy = _validate_local_abs_path(os.environ.get('TOKENBAR_AGY_DIR'))
    if extra_agy is not None:
        agy_roots.append((extra_agy, '*/brain/*'))
    seen_agy = set()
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
                if key not in seen_agy:
                    seen_agy.add(key)
                    yield 'agy', full
                continue
            for chunk in sorted(log_dir.glob('chunks/transcript_full/*.jsonl')):
                if chunk.is_symlink() or not chunk.is_file():
                    continue
                key = str(chunk)
                if key not in seen_agy:
                    seen_agy.add(key)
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
        model_name = normalize(model)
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
        key_id = event_id(app, session, key)
        row = [t, digest(session), model_name, nums[0], nums[1], nums[2], nums[3], app]
        counts[app + '_fragments'] += 1
        if key_id not in records or t >= records[key_id][0]:
            records[key_id] = row

    for app, path in iter_files(home):
        counts[app + '_files'] += 1
        try:
            raw_bytes = path.read_bytes()
            if app in SESSION_APPS:
                counts[app + '_invalid'] += read_session(app, path, raw_bytes, record)
            elif app == 'grokbuild':
                data = json.loads(raw_bytes)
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
                raw_lines = raw_bytes.splitlines(keepends=True)
                if raw_lines and not raw_lines[-1].endswith((b'\n', b'\r')):
                    if raw_lines[-1].strip():
                        try:
                            json.loads(raw_lines[-1])
                        except (json.JSONDecodeError, UnicodeDecodeError):
                            raw_lines.pop()
                if app == 'codex':
                    tail_rows, _, _, bad_count = parse_codex_lines(
                        raw_lines,
                        path,
                        digest(str(path)),
                        cutoff,
                        existing_legacy_by_sid=None,
                        normalize_fn=normalize,
                        inclusive_cut=True,
                    )
                    counts['codex_invalid'] += bad_count
                    for tail_id, ts, row_app, model_name, sid_digest, i, o, r, w in tail_rows:
                        if ts <= 0 or ts >= MAX_TIME:
                            counts['codex_invalid'] += 1
                            continue
                        if not MODEL_RE.fullmatch(model_name):
                            counts['codex_invalid'] += 1
                            continue
                        try:
                            nums = [valid_int(i), valid_int(o), valid_int(r), valid_int(w)]
                        except ValueError:
                            counts['codex_invalid'] += 1
                            continue
                        if not any(nums):
                            continue
                        counts['codex_fragments'] += 1
                        row = [ts, sid_digest, model_name, nums[0], nums[1], nums[2], nums[3], row_app]
                        if tail_id not in records or ts >= records[tail_id][0]:
                            records[tail_id] = row
                else:
                    for line in raw_lines:
                        if not should_parse_jsonl_line(app, line):
                            continue
                        try:
                            payload = json.loads(line)
                            if not isinstance(payload, dict):
                                counts[app + '_invalid'] += 1
                                continue
                            item = parse_event(app, payload, path)
                            if item:
                                record(app, *item)
                        except (json.JSONDecodeError, UnicodeDecodeError, KeyError, ValueError, TypeError, AttributeError):
                            counts[app + '_invalid'] += 1
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            counts[app + '_invalid'] += 1

    for app, path, sql in usage_databases(home):
        counts[app + '_files'] += 1
        try:
            with closing(readonly(path)) as db:
                for row in db.execute(sql, (cutoff * 1000,)):
                    try:
                        record(app, *database_event(app, row))
                    except (ValueError, TypeError, AttributeError, OverflowError):
                        counts[app + '_invalid'] += 1
        except (sqlite3.Error, OSError):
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
    export_warnings = sorted(
        k[:-len('_invalid')]
        for k, v in counts.items()
        if k.endswith('_invalid') and v > 0
    )
    return {
        'schema': SCHEMA,
        'generated_at': int(time.time()),
        'counts': dict(counts),
        'warnings': export_warnings,
        'complete': len(export_warnings) == 0,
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
        'warnings': list(payload.get('warnings') or []),
        'complete': bool(payload.get('complete', True)),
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


def make_server(home, host='127.0.0.1', port=8765, token='', allow_unauthenticated=False):
    cache = _ExportCache(home)
    expected_token = (token or '').strip()
    if expected_token and not TOKEN_RE.fullmatch(expected_token):
        raise ValueError('TOKENBAR_TOKEN 仅支持 1-512 位可见 ASCII 字符且不能包含空白')
    if not expected_token and not _is_loopback_bind(host) and not allow_unauthenticated:
        raise ValueError(
            '非回环地址监听必须设置 TOKENBAR_TOKEN / --token（如需显式跳过鉴权请附加 --allow-unauthenticated）'
        )
    expected_token_bytes = expected_token.encode('utf-8') if expected_token else b''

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
            if not expected_token_bytes:
                return True
            header = (self.headers.get('Authorization') or '').strip()
            if not header.lower().startswith('bearer '):
                return False
            supplied = header[7:].strip()
            try:
                supplied_bytes = supplied.encode('utf-8')
            except UnicodeEncodeError:
                return False
            return hmac.compare_digest(supplied_bytes, expected_token_bytes)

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
    parser.add_argument('--token', default=None, help='Bearer token for --serve (prefer TOKENBAR_TOKEN env; or "auto")')
    parser.add_argument(
        '--allow-unauthenticated',
        action='store_true',
        help='Allow binding to a non-loopback address without a Bearer token (unsafe)',
    )
    args = parser.parse_args(argv)

    home = Path(args.home).expanduser() if args.home else _default_home()

    if args.serve:
        if args.token is not None and args.token != 'auto' and args.token.strip():
            print(
                'Warning: passing --token on the command line exposes it in process lists; prefer TOKENBAR_TOKEN env.',
                file=sys.stderr,
                flush=True,
            )
        token = args.token if args.token is not None else os.environ.get('TOKENBAR_TOKEN', '')
        if token == 'auto':
            token = secrets.token_urlsafe(24)
            print('TOKENBAR_TOKEN=' + token, file=sys.stderr, flush=True)
        try:
            server = make_server(
                home,
                host=args.host,
                port=args.port,
                token=token,
                allow_unauthenticated=args.allow_unauthenticated,
            )
        except ValueError as exc:
            print('Error: ' + str(exc), file=sys.stderr, flush=True)
            return 2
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
