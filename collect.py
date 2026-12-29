"""Local usage importer. Never persist prompts, responses, credentials or project paths."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import datetime as dt
import hashlib
import importlib.util
import json
import math
import ntpath
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from zoneinfo import ZoneInfo

HOME = Path.home()
ROOT = (Path(os.environ.get('LOCALAPPDATA', HOME / 'AppData/Local')) / 'TokenBar'
        if sys.platform == 'win32' else HOME / 'Library/Application Support/TokenBar')
CC = HOME / '.cc-switch/cc-switch.db'
OC = HOME / '.local/share/opencode/opencode.db'
if sys.platform == 'win32' and not OC.exists():
    OC = Path(os.environ.get('APPDATA', HOME / 'AppData/Roaming')) / 'opencode/opencode.db'
warnings = set()
PARSER_VERSIONS = {
    'codex': 2,
    'claude': 2,
    'codebuddy': 2,
    'workbuddy': 2,
    'copilot': 2,
    'gemini': 2,
    'agy': 2,
    'grokbuild': 2,
}
UUID_RE = re.compile(r'([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})$')
LINE_MARKERS = {
    'claude': (b'"usage"', b'\\u0075'),
    'codebuddy': (b'"usage"', b'\\u0075'),
    'workbuddy': (b'"usage"', b'\\u0075'),
    'agy': (b'PLANNER_RESPONSE', b'\\u0050'),
    'copilot': (b'session.usage_record', b'\\u0073'),
    'gemini': (b'"tokens"', b'\\u0074'),
    'codex': (b'session_meta', b'turn_context', b'token_usage_record', b'token_count', b'\\u00'),
}


def _should_parse_jsonl_line(app, raw_line):
    stripped = raw_line.strip()
    if not stripped:
        return False
    if not (stripped.startswith(b'{') and stripped.endswith(b'}')):
        return True
    markers = LINE_MARKERS.get(app)
    if not markers:
        return True
    return any(m in stripped for m in markers)


def readonly(path):
    return sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=2)


def stamp(value):
    if isinstance(value, str):
        return int(dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp())
    return int(value / 1000 if value > 10**11 else value)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def normalize(model):
    name = (model or 'unknown').lower().split('/')[-1]
    return re.sub(r'[-:]free$|@\d+k$', '', name)


def valid_rate(values, allow_zero=False):
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        return None
    nums = []
    for item in values:
        if isinstance(item, bool) or item is None:
            return None
        try:
            f = float(item)
        except (ValueError, TypeError):
            return None
        if not math.isfinite(f) or f < 0 or f >= 1e9:
            return None
        nums.append(f)
    if not allow_zero and not any(nums):
        return None
    return nums


def read_cc_prices(db, warn):
    prices = {}
    try:
        cols = [r[1] for r in db.execute('pragma table_info(model_pricing)')]
        required = {'model_id', 'input_cost_per_million', 'output_cost_per_million',
                    'cache_read_cost_per_million', 'cache_creation_cost_per_million'}
        if required.issubset(cols):
            query = ('select model_id, input_cost_per_million, output_cost_per_million, '
                     'cache_read_cost_per_million, cache_creation_cost_per_million from model_pricing')
        elif len(cols) >= 6:
            quoted = [c.replace('"', '""') for c in (cols[0], cols[2], cols[3], cols[4], cols[5])]
            query = f'select "{quoted[0]}", "{quoted[1]}", "{quoted[2]}", "{quoted[3]}", "{quoted[4]}" from model_pricing'
        else:
            warn.add('CC Switch 价格不可用')
            return {}
        rows = db.execute(query).fetchall()
    except sqlite3.Error:
        warn.add('CC Switch 价格不可用')
        return {}
    bad = 0
    for key, *values in rows:
        if not isinstance(key, str) or not key.strip():
            bad += 1
            continue
        rate = valid_rate(values, allow_zero=True)
        if rate is None:
            bad += 1
            continue
        if any(rate):
            prices[key.strip().lower()] = rate
    if bad:
        warn.add('CC Switch 部分价格异常')
    return prices


def history(observe=None, warnings_set=None):
    warn = warnings if warnings_set is None else warnings_set
    # Keep daily rollups and unexpired rows from the same SQLite snapshot.
    with closing(readonly(CC)) as db:
        db.execute('begin')
        prices = read_cc_prices(db, warn)
        cut = dict(db.execute('select app_type,max(created_at) from proxy_request_logs group by 1'))
        for app,day in db.execute("select app_type,max(date) from usage_daily_rollups group by 1"):
            end = dt.datetime.fromisoformat(day) + dt.timedelta(days=1)
            cut.setdefault(app, int(end.timestamp())-1)
        rows = []
        for table in ('usage_daily_rollups', 'proxy_request_logs'):
            daily = table == 'usage_daily_rollups'
            # Keep timestamps so changing the reporting zone also works offline.
            day = 'date' if daily else 'created_at'
            sid = "''" if daily else "coalesce(session_id,'')"
            count = 'sum(request_count)' if daily else 'count(*)'
            for date, app, model, session, *numbers in db.execute(f"""
                select {day},app_type,model,{sid},{count},
                sum(case when input_token_semantics=1 then max(0,input_tokens-cache_read_tokens)
                    else input_tokens end),sum(output_tokens),sum(cache_read_tokens),sum(cache_creation_tokens)
                from {table} group by 1,2,3,4"""):
                rows.append([date, app, normalize(model), digest(session) if session else '', *numbers])
        seen = [digest('claude:'+sid+':'+key[8:]) for sid,key in db.execute(
            "select session_id,request_id from proxy_request_logs where app_type='claude' and session_id is not null and request_id like 'session:%'")]
        if observe:
            observe(db)
        return rows, cut, prices, seen


def event(app, x, path):
    kind = x.get('type')
    when = x.get('timestamp')
    if app == 'gemini' and x.get('tokens'):
        u = x['tokens']
        read = u.get('cached',0)
        return when,path.stem,x['id'],x.get('model'),max(0,u['input']-read),u['output']+u.get('thoughts',0),read,0
    if app == 'codex' and kind == 'token_usage_record':
        p = x['payload']
        u = p['usage']
        read = u.get('cached_input_tokens', 0)
        write = u.get('cache_write_input_tokens', 0)
        return when, p['thread_id'], p.get('response_id') or when, p['model'], max(0,u['input_tokens']-read-write), u['output_tokens'], read, write
    if app == 'agy' and kind == 'PLANNER_RESPONSE' and x.get('created_at'):
        return x['created_at'], path.parents[4 if path.parent.name=='transcript_full' else 2].name, x['step_index'], x.get('model'), x.get('input_tokens'), x.get('output_tokens'), x.get('cache_read_tokens'), 0
    if app in ('claude','codebuddy','workbuddy'):
        msg = x.get('message') or {}
        if not isinstance(msg,dict) or not msg.get('usage'):
            return
        u = msg['usage']
        meta = x.get('providerData') or {}
        read = u.get('cache_read_input_tokens',0)
        write = u.get('cache_creation_input_tokens',0)
        key = msg.get('id') or (str(meta.get('messageId'))+':'+str(meta.get('stepSeq')) if meta.get('messageId') else x.get('id',when))
        return when,x.get('sessionId',path.stem),key,msg.get('model') or meta.get('model'),max(0,u.get('input_tokens',0)-(read+write if app!='claude' else 0)),u.get('output_tokens'),read,write
    if app == 'copilot' and kind == 'session.usage_record':
        u = x['data']['usage']
        read,write = u.get('cacheReadTokens',0),u.get('cacheWriteTokens',0)
        return when,u['accounting']['sourceSessionId'],x['id'],u['model'],max(0,u['inputTokens']-read-write),u['outputTokens'],read,write


_UNSET = object()


def _load_sources_config(warnings_set=None):
    config = ROOT / 'sources.json'
    if not config.is_file():
        return {}
    try:
        data = json.loads(config.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('sources.json must be an object')
        return data
    except (OSError, ValueError):
        if warnings_set is not None:
            warnings_set.add('sources.json 格式无效')
        return {}


def _validate_local_abs_path(raw, warning_text, warnings_set=None):
    if raw is None:
        return None
    if not isinstance(raw, str):
        if warnings_set is not None:
            warnings_set.add(warning_text)
        return None
    text = raw.strip()
    if not text:
        return None
    normalized = text.replace('\\', '/')
    if normalized.startswith(('//', '/net/', '/Network/')) or not Path(text).is_absolute():
        if warnings_set is not None:
            warnings_set.add(warning_text)
        return None
    return Path(text)


def resolve_agy_dir(warnings_set=None, config=None):
    warn = warnings if warnings_set is None else warnings_set
    if 'TOKENBAR_AGY_DIR' in os.environ:
        return _validate_local_abs_path(os.environ['TOKENBAR_AGY_DIR'], 'Antigravity 额外目录需使用绝对路径', warn)
    cfg = _load_sources_config(warn) if config is None else config
    return _validate_local_abs_path(cfg.get('agy_dir'), 'Antigravity 额外目录需使用绝对路径', warn)


def files(extra_agy=_UNSET):
    seen_paths = set()
    for app, pattern in [('codex','.codex/*sessions/**/*.jsonl'),
                         ('claude','.claude/projects/**/*.jsonl'),('codebuddy','.codebuddy/projects/**/*.jsonl'),
                         ('workbuddy','.workbuddy-ai/projects/**/*.jsonl'),('copilot','.copilot/session-state/*/events.jsonl'),
                         ('gemini','.gemini/tmp/*/chats/session-*.jsonl'),('grokbuild','.grok/sessions/*/*/usage.json')]:
        for path in HOME.glob(pattern):
            if path.is_symlink() or not path.is_file():
                continue
            key = (app, str(path))
            if key not in seen_paths:
                seen_paths.add(key)
                yield app, path
    roots = [(HOME, '.gemini/antigravity*/brain/*')]
    extra = resolve_agy_dir() if extra_agy is _UNSET else extra_agy
    if extra is not None:
        roots.append((extra, '*/brain/*'))
    for root, pattern in roots:
        for folder in root.glob(pattern):
            log = folder/'.system_generated/logs'
            for path in [log/'transcript_full.jsonl', *log.glob('chunks/transcript_full/*.jsonl')]:
                if path.is_symlink() or not path.is_file():
                    continue
                key = ('agy', str(path))
                if key not in seen_paths:
                    seen_paths.add(key)
                    yield 'agy', path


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


def parse_codex_file(lines, path, file_id, cut_ts, existing_legacy_by_sid):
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
        if not _should_parse_jsonl_line('codex', raw_line):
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
                new_events.append(dict(
                    tail_id=tail_id, ts=ts, sid=sid, sid_digest=digest(sid),
                    model=normalize(model), nums=nums, tid=tid, sig=_sig_four(nums), idx=line_idx,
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
                        model=normalize(model), nums=nums, tid=tid, seq=seq,
                        sig=_sig_four(nums), last_sig=last_net_sig, idx=line_idx,
                    ))
                except (KeyError, ValueError, TypeError, AttributeError):
                    bad_count += 1

    new_by_sid = defaultdict(list)
    legacy_by_sid = defaultdict(list)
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

    for sid_d in set(new_by_sid) | set(legacy_by_sid):
        ne = new_by_sid.get(sid_d, [])
        le = legacy_by_sid.get(sid_d, [])
        for e in ne:
            if e['ts'] > cut_ts and any(e['nums']):
                tail_rows.append((e['tail_id'], e['ts'], 'codex', e['model'], sid_d, *e['nums']))
        pool_turn = Counter((e['tid'], e['sig']) for e in ne)
        pool_sig = Counter(e['sig'] for e in ne)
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
                if e['ts'] > cut_ts and any(e['nums']):
                    tail_rows.append((e['tail_id'], e['ts'], 'codex', e['model'], sid_d, *e['nums']))
                    legacy_add.append((e['tail_id'], sid_d, file_id, digest(e['tid']) if e['tid'] else '', e['seq'], e['sig']))
            else:
                bad_count += 1

        db_pool_turn = Counter((digest(e['tid']) if e['tid'] else '', e['sig']) for e in ne)
        db_pool_sig = Counter(e['sig'] for e in ne)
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


def _has_table(db, name):
    return bool(db.execute("select 1 from sqlite_master where type='table' and name=?", (name,)).fetchone())


def scan(db, cut, pending, extra_agy=_UNSET, warnings_set=None):
    warn = warnings if warnings_set is None else warnings_set
    detected = set()
    pending.setdefault('files', [])
    pending.setdefault('tail', [])
    pending.setdefault('scanned', [])

    def format_row(app, when, session, key, model, *nums):
        t = stamp(when)
        if t <= cut.get(app, 0) or not any(nums):
            return None
        return (digest(f'{app}:{session}:{key}'), t, app, normalize(model),
                digest(str(session)), *[int(n or 0) for n in nums])

    prev_state = {}
    if _has_table(db, 'scan_state'):
        for row in db.execute('select app,file_id,parser_version,size,mtime_ns,device,inode,status,bad_count,generation from scan_state'):
            prev_state[(row[0], row[1])] = row[2:]
    existing_legacy_by_sid = defaultdict(list)
    if _has_table(db, 'codex_legacy'):
        for tail_id, sid_d, turn_hash, seq, sig in db.execute('select tail_id,sid,turn_id,turn_seq,usage_sig from codex_legacy'):
            existing_legacy_by_sid[sid_d].append((tail_id, turn_hash, seq, sig))

    for app, path in files(extra_agy=extra_agy):
        try:
            st = path.stat()
            if st.st_size:
                detected.add(app)
            cut_ts = cut.get(app, 0)
            if st.st_mtime < cut_ts:
                continue
            file_id = digest(str(path))
            ver = PARSER_VERSIONS.get(app, 1)
            prev = prev_state.get((app, file_id))
            dev = str(getattr(st, 'st_dev', ''))
            ino = str(getattr(st, 'st_ino', ''))
            if prev is not None and prev[:5] == (ver, st.st_size, st.st_mtime_ns, dev, ino):
                if prev[5] == 'partial':
                    warn.add(app)
                continue
            prev_gen = prev[7] if prev is not None else None
            next_gen = 1 if prev_gen is None else prev_gen + 1
            with path.open('rb') as stream:
                fst = os.fstat(stream.fileno())
                if fst.st_size:
                    detected.add(app)
                raw = stream.read(fst.st_size)
                fst2 = os.fstat(stream.fileno())
            st_after = path.stat()
            if (fst2.st_size < fst.st_size
                    or str(getattr(fst2, 'st_dev', '')) != str(getattr(fst, 'st_dev', ''))
                    or str(getattr(fst2, 'st_ino', '')) != str(getattr(fst, 'st_ino', ''))
                    or str(getattr(st_after, 'st_ino', '')) != str(getattr(fst, 'st_ino', ''))):
                continue
            fdev = str(getattr(fst, 'st_dev', ''))
            fino = str(getattr(fst, 'st_ino', ''))
            file_tail = []
            legacy_add = []
            legacy_del = []
            bad_count = 0
            pending_tail = False

            if app == 'grokbuild':
                try:
                    data = json.loads(raw)
                    for turn in data['turns']:
                        for model, u in turn['modelUsage'].items():
                            read = u.get('cachedReadTokens', 0)
                            row = format_row(app, turn['endedAt'], data['sessionId'],
                                             str(turn['turnNumber']) + model, model,
                                             max(0, u['inputTokens'] - read), u['outputTokens'],
                                             read, u.get('cacheCreationTokens', 0))
                            if row:
                                file_tail.append(row)
                except (json.JSONDecodeError, UnicodeDecodeError, KeyError, ValueError, TypeError, AttributeError):
                    bad_count += 1
            else:
                raw_lines = raw.splitlines(keepends=True)
                if raw_lines and not raw_lines[-1].endswith((b'\n', b'\r')):
                    if raw_lines[-1].strip():
                        try:
                            json.loads(raw_lines[-1])
                        except (json.JSONDecodeError, UnicodeDecodeError):
                            raw_lines.pop()
                            pending_tail = True
                if app == 'codex':
                    file_tail, legacy_add, legacy_del, bad_count = parse_codex_file(
                        raw_lines, path, file_id, cut_ts, existing_legacy_by_sid
                    )
                    if pending_tail:
                        legacy_del = []
                else:
                    for line in raw_lines:
                        if not _should_parse_jsonl_line(app, line):
                            continue
                        try:
                            obj = json.loads(line)
                            if not isinstance(obj, dict):
                                bad_count += 1
                                continue
                            item = event(app, obj, path)
                            if item:
                                row = format_row(app, *item)
                                if row:
                                    file_tail.append(row)
                        except (json.JSONDecodeError, UnicodeDecodeError, KeyError, ValueError, TypeError, AttributeError):
                            bad_count += 1
            status = 'partial' if bad_count else ('pending_tail' if pending_tail else 'ok')
            if status == 'partial':
                warn.add(app)
            state_row = (app, file_id, ver, fst.st_size, fst.st_mtime_ns, fdev, fino, status, bad_count, next_gen)
            scanned_row = (file_id, fst.st_mtime_ns) if status in ('ok', 'partial') else None
            pending['files'].append(dict(
                app=app, file_id=file_id, prev_gen=prev_gen,
                state_row=state_row, scanned_row=scanned_row,
                tail=file_tail, legacy_add=legacy_add, legacy_del=legacy_del,
            ))
        except (OSError, ValueError, KeyError, TypeError):
            warn.add(app)
    if OC.exists():
        try:
            with closing(readonly(OC)) as source:
                detected.add('opencode')
                for sid, key, t, data in source.execute("""select session_id,id,time_created,data from session_message
                    where type in ('assistant','compaction') and time_created>=?""", (cut.get('opencode', 0) * 1000,)):
                    try:
                        x = json.loads(data)
                        u = x.get('tokens')
                        if u:
                            cache = u.get('cache') or {}
                            row = format_row('opencode', t, sid, key, (x.get('model') or {}).get('id'),
                                             u['input'], u['output'] + u.get('reasoning', 0),
                                             cache.get('read'), cache.get('write'))
                            if row:
                                pending['tail'].append(row)
                    except (json.JSONDecodeError, KeyError, ValueError, TypeError, AttributeError):
                        warn.add('opencode')
        except sqlite3.Error:
            warn.add('opencode')
    return sorted(detected)


def ensure_remote_schema(db):
    db.executescript("""
        create table if not exists remote_sources(
            id text primary key,
            name text not null,
            kind text not null,
            config text not null default '{}',
            enabled integer not null default 1,
            auto_sync integer not null default 1,
            last_sync integer not null default 0,
            last_error text not null default '',
            created_at integer not null default 0,
            sort_order integer not null default 0
        );
        create table if not exists remote_events(
            source_id text not null,
            id text not null,
            t integer not null,
            sid text not null,
            model text not null,
            i integer not null,
            o integer not null,
            r integer not null,
            w integer not null,
            app text not null,
            primary key(source_id, id)
        );
        create index if not exists idx_remote_events_source on remote_events(source_id);
        create table if not exists meta(key text primary key, value text not null);
    """)


def migrate_legacy_gcp(db, warnings_set=None):
    warn = warnings if warnings_set is None else warnings_set
    row = db.execute("select value from meta where key='legacy_gcp_migrated'").fetchone()
    if row and row[0] == '1':
        return
    tables = {name for name, in db.execute("select name from sqlite_master where type='table'")}
    merged = {}
    if 'gcp_cache' in tables:
        try:
            cached = db.execute('select data from gcp_cache where id=1').fetchone()
            if cached and cached[0]:
                data = json.loads(cached[0])
                if isinstance(data, dict):
                    for key, vals in data.items():
                        if isinstance(vals, list) and len(vals) >= 7:
                            t, sid, model, i, o, r, w = vals[:7]
                            app = vals[7] if len(vals) > 7 and isinstance(vals[7], str) else 'claude'
                            merged[key] = (int(t), str(sid), normalize(str(model)), int(i), int(o), int(r), int(w), app)
        except (sqlite3.Error, ValueError, TypeError):
            warn.add('旧 GCP 缓存迁移失败')
    if 'gcp_remote' in tables:
        try:
            for key, t, sid, model, i, o, r, w, app in db.execute('select id,t,sid,model,i,o,r,w,app from gcp_remote'):
                cand = (int(t), str(sid), normalize(str(model)), int(i), int(o), int(r), int(w), str(app))
                if key not in merged or cand[0] >= merged[key][0]:
                    merged[key] = cand
        except (sqlite3.Error, ValueError, TypeError):
            warn.add('旧 GCP 快照迁移失败')
    now = int(time.time())
    with db:
        if merged:
            db.execute(
                """insert or ignore into remote_sources
                   (id,name,kind,config,enabled,auto_sync,last_sync,last_error,created_at,sort_order)
                   values(?,?,?,?,?,?,?,?,?,?)""",
                ('legacy-gcp', 'GCP 历史', 'snapshot', '{}', 1, 0, now, '', now, 0),
            )
            db.executemany(
                """insert or ignore into remote_events
                   (source_id,id,t,sid,model,i,o,r,w,app)
                   values(?,?,?,?,?,?,?,?,?,?)""",
                [('legacy-gcp', key, *vals) for key, vals in merged.items()],
            )
        db.execute("insert or replace into meta values('legacy_gcp_migrated','1')")


def list_remote_sources(db):
    rows = db.execute("""
        select s.id, s.name, s.kind, s.config, s.enabled, s.auto_sync,
               s.last_sync, s.last_error, coalesce(c.cnt, 0)
        from remote_sources s
        left join (select source_id, count(*) as cnt from remote_events group by source_id) c
          on c.source_id = s.id
        order by s.sort_order, s.created_at, s.id
    """).fetchall()
    result = []
    for sid, name, kind, raw_cfg, enabled, auto_sync, last_sync, last_error, records in rows:
        try:
            cfg = json.loads(raw_cfg or '{}')
            if not isinstance(cfg, dict):
                cfg = {}
        except ValueError:
            cfg = {}
        endpoint = cfg.get('url', '') if kind == 'http' else cfg.get('target', '') if kind == 'ssh' else ''
        port = cfg.get('port', 22)
        if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
            port = 22
        result.append({
            'id': sid,
            'name': name,
            'kind': kind,
            'enabled': bool(enabled),
            'auto_sync': bool(auto_sync),
            'last_sync': int(last_sync or 0),
            'last_error': last_error or '',
            'records': int(records or 0),
            'endpoint': str(endpoint or ''),
            'has_token': bool(cfg.get('token')),
            'port': port,
            'python': str(cfg.get('python') or 'python3'),
            'identity': str(cfg.get('identity') or ''),
        })
    return result


def remote_rows(db, seen, zone=None):
    local_ids = set(seen)
    has_legacy = db.execute(
        "select 1 from remote_sources where id='legacy-gcp' and enabled=1"
    ).fetchone() is not None
    if has_legacy and db.execute(
        "select 1 from sqlite_master where type='table' and name='tail'"
    ).fetchone():
        local_ids.update(key for key, in db.execute("select id from tail where app in ('claude','agy')"))
    grouped = {}
    for source_id, key, t, sid, model, i, o, r, w, app in db.execute("""
        select e.source_id, e.id, e.t, e.sid, e.model, e.i, e.o, e.r, e.w, e.app
        from remote_events e
        join remote_sources s on s.id = e.source_id
        where s.enabled = 1
    """):
        if source_id == 'legacy-gcp' and key in local_ids:
            continue
        day = dt.datetime.fromtimestamp(t, zone).date().isoformat()
        group = (day, app, model, sid, source_id)
        counts = grouped.setdefault(group, [0] * 5)
        counts[0] += 1
        counts[1] += int(i)
        counts[2] += int(o)
        counts[3] += int(r)
        counts[4] += int(w)
    return [[day, app, model, sid, *counts, source_id]
            for (day, app, model, sid, source_id), counts in grouped.items()]


# USD per million tokens: input, output, cache read, cache write.
DEFAULT_RATE = [0.30, 1.20, 0.006, 0]


def price_candidates(name):
    # Only strip recognized variants. Keep revision numbers and families intact.
    if name.startswith('auto-gemini-'):
        name = name[5:]
        yield name
    while True:
        if name.startswith('claude-'):
            canonical = re.sub(r'^(claude-(?:haiku|sonnet|opus)-\d+)\.(\d+)', r'\1-\2', name)
            if canonical != name:
                name = canonical
                yield name
                continue
        base = re.sub(r'[-:](?:xhigh|high|medium|low|orchestrator)$','',name)
        if base.startswith(('claude-','gpt-','gemini-')):
            base = re.sub(r'-(?:thinking|\d{4}-\d{2}-\d{2}|20\d{6})$', '', base)
        if base.startswith('gemini-'):
            base = re.sub(r'-(?:task|tiered)$','',base)
        if base == name:
            break
        name = base
        yield name


def load_builtin_prices(warnings_set=None):
    warn = warnings if warnings_set is None else warnings_set
    path = Path(__file__).resolve().with_name('builtin_prices.json')
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(raw, dict) or not isinstance(raw.get('models'), dict):
            raise ValueError('invalid builtin_prices.json')
        models = {}
        for k, v in raw['models'].items():
            if not isinstance(k, str) or not k.strip() or k.strip() == '*':
                continue
            rate = valid_rate(v, allow_zero=False)
            if rate is not None:
                models[k.strip().lower()] = rate
        raw_aliases = raw.get('aliases') or {}
        if not isinstance(raw_aliases, dict):
            raise ValueError('invalid aliases')
        aliases = {}
        for k, v in raw_aliases.items():
            if not isinstance(k, str) or not isinstance(v, str):
                continue
            ks, vs = k.strip().lower(), v.strip().lower()
            if not ks or not vs or ks == '*' or vs == '*' or ks == vs:
                continue
            aliases[ks] = vs
        # Break any cycles defensively.
        clean_aliases = {}
        for k, target in aliases.items():
            seen = {k}
            cur = target
            cycle = False
            while cur in aliases:
                if cur in seen:
                    cycle = True
                    break
                seen.add(cur)
                cur = aliases[cur]
            if not cycle:
                clean_aliases[k] = target
        return models, clean_aliases
    except (OSError, ValueError, TypeError, AttributeError):
        warn.add('内置价格表不可用')
        return {}, {}


def canonical_model(name):
    cands = []
    for base in price_candidates(name):
        if base and base != '*' and base not in cands:
            cands.append(base)
    if cands and cands[-1] != name:
        return cands[-1]
    return None


def resolve_pricing(models, prices, builtin=None, builtin_aliases=None):
    cc = {}
    for k, v in (prices or {}).items():
        if isinstance(k, str):
            rate = valid_rate(v, allow_zero=False)
            if rate is not None:
                cc[k.lower()] = rate
    bi = {}
    for k, v in (builtin or {}).items():
        if isinstance(k, str):
            rate = valid_rate(v, allow_zero=False)
            if rate is not None:
                bi[k.lower()] = rate
    b_aliases = builtin_aliases or {}

    def lookup_in(table, model):
        if model in table:
            return table[model], None
        ordered = []
        for cand in price_candidates(model):
            if cand and cand != '*' and cand != model and cand not in ordered:
                ordered.append(cand)
        extra = []
        if model in b_aliases:
            extra.append(b_aliases[model])
        for cand in ordered:
            if cand in b_aliases:
                extra.append(b_aliases[cand])
        for cand in extra:
            if cand and cand != '*' and cand != model and cand not in ordered:
                ordered.append(cand)
        for cand in ordered:
            if cand in table:
                return table[cand], cand
        return None, None

    rates, aliases, canonical = {}, {}, {}
    for model in set(models):
        canon = canonical_model(model)
        if canon:
            canonical[model] = canon
        rate, hit = lookup_in(cc, model)
        if rate is None:
            rate, hit = lookup_in(bi, model)
        if rate is not None:
            rates[model] = rate
            if hit is not None and hit != model:
                aliases[model] = hit
    return rates, aliases, canonical


def resolve_prices(models, prices):
    rates, aliases, _ = resolve_pricing(models, prices, builtin={}, builtin_aliases={})
    return rates, aliases


def group_days(rows, zone):
    grouped = {}
    for when,app,model,sid,*nums in rows:
        # Original daily rollups and old offline caches have no time of day.
        day = when if isinstance(when,str) else dt.datetime.fromtimestamp(when,zone).date().isoformat()
        counts = grouped.setdefault((day,app,model,sid),[0]*5)
        for i,n in enumerate(nums):
            counts[i] += n
    return [[*key,*values] for key,values in grouped.items()]


def load_projects():
    path = Path(__file__).resolve().with_name('projects.py')
    spec = importlib.util.spec_from_file_location('tokenbar_projects', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(zone=None, labels=True):
    os.umask(0o077)
    ROOT.mkdir(parents=True,exist_ok=True)
    db_path = ROOT/'usage.sqlite'
    with closing(sqlite3.connect(db_path, timeout=15)) as db:
        if os.name == 'posix':
            try:
                os.chmod(db_path, 0o600)
            except OSError:
                pass
        snapshot(db, zone, labels)


def snapshot(db, zone, labels):
    run_warnings = set()
    db.executescript("""create table if not exists tail(id primary key,t,app,model,sid,i,o,r,w);
        create table if not exists scanned(id primary key,modified);
        create table if not exists baseline(id primary key,data);
        create table if not exists scan_state(
            app text not null,
            file_id text not null,
            parser_version integer not null,
            size integer not null,
            mtime_ns integer not null,
            device text,
            inode text,
            status text not null,
            bad_count integer not null default 0,
            generation integer not null default 1,
            primary key(app, file_id)
        );
        create table if not exists codex_legacy(
            tail_id text primary key,
            sid text not null,
            file_id text not null,
            turn_id text not null,
            turn_seq integer not null,
            usage_sig text not null
        );""")
    ensure_remote_schema(db)
    migrate_legacy_gcp(db, warnings_set=run_warnings)
    if not labels and db.execute("select 1 from sqlite_master where type='table' and name='project_labels'").fetchone():
        with db:
            db.execute('delete from project_labels')
            if db.execute("select 1 from sqlite_master where type='table' and name='project_meta_state'").fetchone():
                db.execute('update project_meta_state set labels_enabled=0')
    config = _load_sources_config(run_warnings)
    extra_agy = resolve_agy_dir(run_warnings, config)
    meta = observed = None
    try:
        projects = load_projects()
        meta = projects.Metadata(db, HOME, OC, labels, run_warnings, extra_agy=extra_agy)
    except Exception:
        run_warnings.add('项目元数据不可用')

    def observe(source):
        nonlocal observed
        if meta is not None:
            try:
                observed = projects.capture(source, normalize)
            except Exception:
                run_warnings.add('项目归档暂不可用')

    saved = db.execute('select data from baseline where id=1').fetchone()
    before = saved[0] if saved else ''
    rows,cut,prices,seen = (json.loads(before)+[[]])[:4] if before else ([],{}, {},[])
    after = before
    if CC.exists():
        try:
            current = history(observe, warnings_set=run_warnings)
            if (sum(r[4] for r in current[0]) >= sum(r[4] for r in rows)
                    and all(current[1].get(app, 0) >= limit for app, limit in cut.items())):
                rows,cut,prices,seen = current
                after = json.dumps(current)
            else:
                observed = None
                run_warnings.add('CC Switch 快照回退')
        except (sqlite3.Error,ValueError):
            observed = None
            run_warnings.add('CC Switch')

    # Read external files before taking the cache write lock.
    pending = {'tail': [], 'scanned': [], 'files': []}
    detected = scan(db, cut, pending, extra_agy=extra_agy, warnings_set=run_warnings)
    catalog, sources = {}, []
    with db:
        db.execute('begin immediate')
        if db.execute('select data from baseline where id=1').fetchone() != saved:
            raise sqlite3.OperationalError('snapshot changed during refresh')
        if after != before:
            db.execute('insert or replace into baseline values(1,?)', (after,))
        for b in pending['files']:
            cur = db.execute('select generation from scan_state where app=? and file_id=?',
                             (b['app'], b['file_id'])).fetchone()
            if (cur[0] if cur else None) != b['prev_gen']:
                continue
            if b['legacy_del']:
                db.executemany('delete from tail where id=?', ((k,) for k in b['legacy_del']))
                db.executemany('delete from codex_legacy where tail_id=?', ((k,) for k in b['legacy_del']))
            if b['tail']:
                db.executemany('insert or replace into tail values(?,?,?,?,?,?,?,?,?)', b['tail'])
            if b['legacy_add']:
                db.executemany('insert or replace into codex_legacy values(?,?,?,?,?,?)', b['legacy_add'])
            db.execute('insert or replace into scan_state values(?,?,?,?,?,?,?,?,?,?)', b['state_row'])
            if b['scanned_row']:
                db.executemany('insert or replace into scanned values(?,?)', [b['scanned_row']])
        if pending['tail']:
            db.executemany('insert or replace into tail values(?,?,?,?,?,?,?,?,?)', pending['tail'])
        if pending['scanned']:
            db.executemany('insert or replace into scanned values(?,?)', pending['scanned'])
        for app, limit in cut.items():
            db.execute('delete from tail where app=? and t<=?',(app,limit))
        db.executemany('delete from tail where id=?', ((k,) for k in seen))
        db.execute('delete from codex_legacy where tail_id not in (select id from tail)')
        rows = group_days(rows,zone)
        rows.extend(remote_rows(db,seen,zone))
        sources = list_remote_sources(db)
        tail = db.execute('select id,t,app,model,sid,i,o,r,w from tail').fetchall()
        tail_rows = group_days(((t,a,m,s,1,*v) for _,t,a,m,s,*v in tail),zone)
        rows = [[*r[:9], r[9] if len(r)>9 else 'local', False] for r in rows]
        tail_start = len(rows)
        rows.extend([*r[:9], 'local', False] for r in tail_rows)
        if meta is not None:
            db.execute('savepoint attribution')
            try:
                now = int(time.time())
                meta.save(db, now)
                projects.reconcile(db, observed, meta, digest(before), digest(after), now)
                rows, catalog = projects.annotate(db, meta, rows, tail, [], tail_start, zone)
            except Exception:
                db.execute('rollback to attribution')
                run_warnings.add('项目归属暂不可用')
                meta = None
            db.execute('release attribution')
        if meta is None:
            rows = [[*r[:9],r[9] if len(r)>9 else 'local',False,''] for r in rows]
    builtin_models, builtin_aliases = load_builtin_prices(run_warnings)
    rates, aliases, canonical = resolve_pricing((r[2] for r in rows), prices, builtin_models, builtin_aliases)
    # Keep fallback separate so unmatched models remain identifiable in Pricing.
    rates['*'] = DEFAULT_RATE
    now = dt.datetime.now(zone)
    print(json.dumps(dict(clock=now.strftime("%H:%M:%S"), today=now.date().isoformat(),
                          rows=rows, projects=catalog, detected=detected, prices=rates, aliases=aliases,
                          canonicalModels=canonical, sources=sources, warnings=sorted(run_warnings))))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('zone', nargs='?', default='local')
    parser.add_argument('--no-project-labels', action='store_true')
    args = parser.parse_args()
    main(ZoneInfo(args.zone) if args.zone != 'local' else None, not args.no_project_labels)
