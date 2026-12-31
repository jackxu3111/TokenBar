"""Local usage importer. Never persist prompts, responses, credentials or project paths."""
import math
import os
import stat
import sys


def _data_directory():
    home = os.path.expanduser('~')
    if sys.platform == 'win32':
        parent = os.environ.get('LOCALAPPDATA', os.path.join(home, 'AppData', 'Local'))
    else:
        parent = os.path.join(home, 'Library', 'Application Support')
    return os.path.join(parent, 'TokenBar')


def read_status(path, now=None):
    """Read only the GUI's bounded, versioned summary. Never echo unknown fields."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise ValueError
        with open(path, 'rb') as stream:
            raw = stream.read(4097)
    except FileNotFoundError:
        return dict(state='uninitialized', stale=True)
    except (OSError, ValueError):
        return dict(state='unavailable', stale=True)

    import datetime as dt
    import json
    from zoneinfo import ZoneInfo
    try:
        if len(raw) > 4096:
            raise ValueError
        data = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(data, dict) or type(data['version']) is not int or data['version'] != 1:
            raise ValueError
        day = dt.date.fromisoformat(data['date'])
        zone_id = data['timezone']
        if not isinstance(zone_id, str) or not zone_id.isascii() or not zone_id.isprintable() or len(zone_id) > 128:
            raise ValueError
        zone = None if zone_id == 'local' else ZoneInfo(zone_id)
        if not isinstance(data['updated_at'], str):
            raise ValueError
        updated = dt.datetime.fromisoformat(data['updated_at'].replace('Z', '+00:00'))
        if updated.tzinfo is None:
            raise ValueError
        now = now or dt.datetime.now(dt.timezone.utc)
        age = (now - updated).total_seconds()
        result = dict(version=1, date=day.isoformat(), timezone=zone_id,
                      updated_at=updated.astimezone(dt.timezone.utc).isoformat().replace('+00:00', 'Z'))
        for period in ('today', 'week'):
            tokens = data[period + '_tokens']
            cost = data[period + '_cost_usd']
            if type(tokens) is not int or not 0 <= tokens < 2**63:
                raise ValueError
            if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
                raise ValueError
            result[period + '_tokens'] = tokens
            result[period + '_cost_usd'] = cost
        if result['today_tokens'] > result['week_tokens'] or result['today_cost_usd'] > result['week_cost_usd']:
            raise ValueError
        stale = not 0 <= age < 600 or day != now.astimezone(zone).date() or day != updated.astimezone(zone).date()
        result.update(state='stale' if stale else 'ok', stale=stale)
        return result
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return dict(state='unavailable', stale=True)


def print_status(as_json):
    summary = read_status(os.path.join(_data_directory(), 'status.json'))
    if as_json:
        import json
        print(json.dumps(summary, separators=(',', ':')))
    elif summary['stale']:
        print('TokenBar ' + summary['state'])
    else:
        print('Today {today_tokens:,} ${today_cost_usd:.2f} | Week {week_tokens:,} ${week_cost_usd:.2f}'.format(**summary))


# The prompt path stops before argparse, SQLite, remote_agent and all log probes.
if __name__ == '__main__' and any(flag in sys.argv[1:] for flag in ('--status', '--plain', '--json')):
    flags = sorted(sys.argv[1:])
    if flags not in (['--status'], ['--plain', '--status'], ['--json', '--status']):
        print('usage: collect.py --status [--plain | --json]', file=sys.stderr)
        sys.exit(2)
    print_status('--json' in flags)
    sys.exit(0)


import argparse
from collections import Counter, defaultdict
from contextlib import closing
import datetime as dt
import hashlib
import importlib.util
import json
import ntpath
from pathlib import Path
import re
import sqlite3
import time
import urllib.parse
from zoneinfo import ZoneInfo

HOME = Path.home()
ROOT = Path(_data_directory())
CC = HOME / '.cc-switch/cc-switch.db'
OC = HOME / '.local/share/opencode/opencode.db'
if sys.platform == 'win32' and not OC.exists():
    OC = Path(os.environ.get('APPDATA', HOME / 'AppData/Roaming')) / 'opencode/opencode.db'
warnings = set()
PARSER_VERSIONS = {
    'codex': 4,
    'claude': 5,
    'codebuddy': 2,
    'workbuddy': 2,
    'qoder': 1,
    'copilot': 2,
    'gemini': 2,
    'agy': 3,
    'grokbuild': 2,
}
MAX_SAFE_INT = (1 << 62) - 1
MAX_EVENT_COUNT = 10 ** 12
MAX_EVENT_TIME = 4102444800


def _clamp_int(value):
    num = int(value or 0)
    if num < 0:
        return 0
    return MAX_SAFE_INT if num > MAX_SAFE_INT else num


def load_sibling(name):
    path = Path(__file__).resolve().with_name(name + '.py')
    spec = importlib.util.spec_from_file_location('tokenbar_' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_AGENT = sys.modules.get('remote_agent')
if not hasattr(_AGENT, 'parse_codex_lines'):
    _AGENT = load_sibling('remote_agent')
UUID_RE = _AGENT.UUID_RE
LINE_MARKERS = _AGENT.LINE_MARKERS


def _should_parse_jsonl_line(app, raw_line):
    return _AGENT.should_parse_jsonl_line(app, raw_line)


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
    return _AGENT.parse_event(app, x, path)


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
    for app, pattern in _AGENT.LOG_PATTERNS:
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
            if folder.is_symlink():
                continue
            log = folder/'.system_generated/logs'
            full = log/'transcript_full.jsonl'
            if full.is_file() and not full.is_symlink():
                key = ('agy', str(full))
                if key not in seen_paths:
                    seen_paths.add(key)
                    yield 'agy', full
                continue
            for path in sorted(log.glob('chunks/transcript_full/*.jsonl')):
                if path.is_symlink() or not path.is_file():
                    continue
                key = ('agy', str(path))
                if key not in seen_paths:
                    seen_paths.add(key)
                    yield 'agy', path


def _usage_four(u):
    return _AGENT._usage_four(u)


def _to_net_four(raw):
    return _AGENT._to_net_four(raw)


def _sig_four(nums):
    return _AGENT._sig_four(nums)


def parse_codex_file(lines, path, file_id, cut_ts, existing_legacy_by_sid, cache_checks=None):
    return _AGENT.parse_codex_lines(
        lines, path, file_id, cut_ts, existing_legacy_by_sid=existing_legacy_by_sid,
        normalize_fn=normalize, inclusive_cut=False, cache_checks=cache_checks,
    )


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
        return (_AGENT.event_id(app, session, key), t, app, normalize(model),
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
            cache_checks = {}
            legacy_add = []
            legacy_del = []
            bad_count = 0
            pending_tail = False

            if app in _AGENT.SESSION_APPS:
                def add_event(*args):
                    row = format_row(*args)
                    if row:
                        file_tail.append(row)
                try:
                    bad_count = _AGENT.read_session(app, path, raw, add_event)
                except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
                    bad_count += 1
            elif app == 'grokbuild':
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
                        raw_lines, path, file_id, cut_ts, existing_legacy_by_sid, cache_checks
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
                                    if app == 'claude':
                                        _AGENT.record_cache_check(cache_checks, row[0], row[1], app,
                                                                  row[3], obj['message']['usage'])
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
                tail=file_tail, legacy_add=legacy_add, legacy_del=legacy_del, cache_checks=cache_checks,
            ))
        except (OSError, ValueError, KeyError, TypeError):
            warn.add(app)
    for app, path, sql in _AGENT.usage_databases(HOME):
        try:
            with closing(readonly(path)) as source:
                cursor = source.execute(sql, (cut.get(app, 0) * 1000,))
                detected.add(app)
                for item in cursor:
                    try:
                        row = format_row(app, *_AGENT.database_event(app, item))
                        if row:
                            pending['tail'].append(row)
                    except (ValueError, TypeError, AttributeError, OverflowError):
                        warn.add(app)
        except (sqlite3.Error, OSError):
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
    db.execute('pragma foreign_keys = on')
    db.executescript("""
        create table if not exists remote_sources(
            id text primary key,
            name text not null,
            kind text not null,
            config text not null default '{}',
            enabled integer not null default 1,
            auto_sync integer not null default 1,
            last_sync integer not null default 0,
            last_attempt integer not null default 0,
            last_error text not null default '',
            created_at integer not null default 0,
            sort_order integer not null default 0,
            config_version integer not null default 1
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
            primary key(source_id, id),
            foreign key(source_id) references remote_sources(id) on delete cascade
        );
        create index if not exists idx_remote_events_source on remote_events(source_id);
        create table if not exists remote_device_snapshots(
            source_id text primary key references remote_sources(id) on delete cascade,
            device_id text not null unique,
            generated_at integer not null,
            records integer not null,
            data text not null
        );
        create table if not exists meta(key text primary key, value text not null);
    """)
    cols = {row[1] for row in db.execute('pragma table_info(remote_sources)').fetchall()}
    if 'config_version' not in cols:
        db.execute('alter table remote_sources add column config_version integer not null default 1')
    if 'last_attempt' not in cols:
        db.execute('alter table remote_sources add column last_attempt integer not null default 0')
    with db:
        db.execute('delete from remote_events where source_id not in (select id from remote_sources)')


def _valid_legacy_row(t, sid, model, i, o, r, w, app):
    if any(isinstance(v, bool) for v in (t, i, o, r, w)):
        return None
    ts = int(t)
    if not (0 < ts < MAX_EVENT_TIME):
        return None
    nums = []
    for raw in (i, o, r, w):
        val = int(raw)
        if not (0 <= val < MAX_EVENT_COUNT):
            return None
        nums.append(val)
    if not any(nums):
        return None
    app_str = str(app or '').strip().lower()
    if not app_str:
        return None
    sid_str = '' if sid is None else str(sid)
    return (ts, sid_str, normalize(str(model or 'unknown')), *nums, app_str)


def migrate_legacy_gcp(db, warnings_set=None):
    warn = warnings if warnings_set is None else warnings_set
    row = db.execute("select value from meta where key='legacy_gcp_migrated'").fetchone()
    if row and row[0] == '1':
        return
    tables = {name for name, in db.execute("select name from sqlite_master where type='table'")}
    merged = {}
    read_failed = False
    bad_rows = 0
    if 'gcp_cache' in tables:
        try:
            cached = db.execute('select data from gcp_cache where id=1').fetchone()
            if cached and cached[0]:
                data = json.loads(cached[0])
                if not isinstance(data, dict):
                    read_failed = True
                    warn.add('旧 GCP 缓存迁移失败')
                else:
                    for key, vals in data.items():
                        if not isinstance(vals, list) or len(vals) < 7:
                            bad_rows += 1
                            continue
                        try:
                            t, sid, model, i, o, r, w = vals[:7]
                            app = vals[7] if len(vals) > 7 and isinstance(vals[7], str) else 'claude'
                            cand = _valid_legacy_row(t, sid, model, i, o, r, w, app)
                            if cand is None:
                                bad_rows += 1
                                continue
                            if key not in merged or cand[0] >= merged[key][0]:
                                merged[key] = cand
                        except (ValueError, TypeError):
                            bad_rows += 1
        except (sqlite3.Error, ValueError, TypeError):
            read_failed = True
            warn.add('旧 GCP 缓存迁移失败')
    if 'gcp_remote' in tables:
        try:
            for key, t, sid, model, i, o, r, w, app in db.execute('select id,t,sid,model,i,o,r,w,app from gcp_remote'):
                try:
                    cand = _valid_legacy_row(t, sid, model, i, o, r, w, app)
                    if cand is None:
                        bad_rows += 1
                        continue
                    if key not in merged or cand[0] >= merged[key][0]:
                        merged[key] = cand
                except (ValueError, TypeError):
                    bad_rows += 1
        except (sqlite3.Error, ValueError, TypeError):
            read_failed = True
            warn.add('旧 GCP 快照迁移失败')
    if bad_rows:
        warn.add('旧 GCP 迁移跳过异常记录')
    now = int(time.time())
    with db:
        if merged:
            db.execute(
                """insert or ignore into remote_sources
                   (id,name,kind,config,enabled,auto_sync,last_sync,last_error,created_at,sort_order,config_version)
                   values(?,?,?,?,?,?,?,?,?,?,1)""",
                ('legacy-gcp', 'GCP 历史', 'snapshot', '{}', 1, 0, now, '', now, 0),
            )
            db.executemany(
                """insert into remote_events(source_id,id,t,sid,model,i,o,r,w,app)
                   values(?,?,?,?,?,?,?,?,?,?)
                   on conflict(source_id,id) do update set
                     t=excluded.t, sid=excluded.sid, model=excluded.model,
                     i=excluded.i, o=excluded.o, r=excluded.r, w=excluded.w, app=excluded.app
                   where excluded.t >= remote_events.t""",
                [('legacy-gcp', key, *vals) for key, vals in merged.items()],
            )
        if not read_failed:
            db.execute("insert or replace into meta values('legacy_gcp_migrated','1')")


# v1.0 stores partial and failed attempts in the same diagnostic column.
PARTIAL_SYNC_PREFIX = '部分远端日志异常：'


def _sync_status(last_sync, last_error):
    if last_error:
        return 'partial' if isinstance(last_error, str) and last_error.startswith(PARTIAL_SYNC_PREFIX) else 'failed'
    return 'success' if last_sync else 'never'


def _sync_time(timestamp, zone):
    # Windows .NET Framework cannot resolve the report's IANA zone directly.
    if not timestamp or not 0 < timestamp <= MAX_EVENT_TIME:
        return ''
    return dt.datetime.fromtimestamp(timestamp, zone).strftime('%m-%d %H:%M')


def _display_sync_error(error):
    # Older databases can contain literal stderr or values from an invalid payload.
    if not error:
        return ''
    if not isinstance(error, str):
        return '同步失败'
    if error.startswith(PARTIAL_SYNC_PREFIX):
        return '部分远端日志异常'
    if error in ('HTTP 连接超时', 'HTTP 连接被拒绝', '无法解析远程域名', '无法连接到远程接口',
                 'TLS/SSL 证书校验失败', 'SSH 连接超时', 'SSH 拉取超时', '无法解析 SSH 主机名',
                 '远程未找到指定的 Python 命令', '接口路径不存在（HTTP 404）'):
        return error
    for category in ('SSH 认证失败', 'SSH 主机指纹校验失败', 'SSH 连接被拒绝', 'SSH 执行失败',
                     '鉴权失败', '远程服务异常', 'HTTP 请求失败', '远程接口返回重定向',
                     '未在系统凭据库中找到已保存的 Bearer 令牌', '不支持的快照协议版本', '无效的智能体标识'):
        if error.startswith(category):
            return category
    return '同步失败，请测试连接'


def display_http_origin(url):
    try:
        parsed = urllib.parse.urlparse(str(url or ''))
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return ''
        host = parsed.hostname.lower()
        if '\\' in host or any(c.isspace() for c in host):
            return ''
        if ':' in host:
            host = f'[{host}]'
        port = f':{parsed.port}' if parsed.port is not None else ''
        return f'{parsed.scheme}://{host}{port}'
    except ValueError:
        return ''


def list_remote_sources(db, zone=None):
    rows = db.execute("""
        select s.id, s.name, s.kind, s.config, s.enabled, s.auto_sync,
               s.last_sync, s.last_attempt, s.last_error, coalesce(d.records, c.cnt, 0)
        from remote_sources s
        left join remote_device_snapshots d on d.source_id = s.id
        left join (select source_id, count(*) as cnt from remote_events group by source_id) c
          on c.source_id = s.id
        order by s.sort_order, s.created_at, s.id
    """).fetchall()
    result = []
    for sid, name, kind, raw_cfg, enabled, auto_sync, last_sync, last_attempt, last_error, records in rows:
        try:
            cfg = json.loads(raw_cfg or '{}')
            if not isinstance(cfg, dict):
                cfg = {}
        except ValueError:
            cfg = {}
        endpoint = display_http_origin(cfg.get('url')) if kind == 'http' else ''
        if kind == 'ssh':
            host = str(cfg.get('target') or '').rsplit('@', 1)[-1]
            if re.fullmatch(r'[A-Za-z0-9._:\[\]-]+', host):
                endpoint = host
        sync_status = _sync_status(last_sync, last_error)
        port = cfg.get('port', 22)
        if port in (None, ''):
            port = 0
        elif not isinstance(port, int) or isinstance(port, bool) or not (0 <= port <= 65535):
            port = 22
        result.append({
            'id': sid,
            'name': name,
            'kind': kind,
            'enabled': bool(enabled),
            'auto_sync': bool(auto_sync),
            'last_sync': int(last_sync or 0),
            'last_attempt': int(last_attempt or 0),
            'last_sync_time': _sync_time(last_sync, zone),
            'last_attempt_time': _sync_time(last_attempt, zone),
            'sync_status': sync_status,
            'last_error': _display_sync_error(last_error),
            'records': int(records or 0),
            'endpoint': str(endpoint or ''),
            'has_token': bool(cfg.get('has_token') or cfg.get('token')),
            'allow_insecure_http': bool(cfg.get('allow_insecure_http')),
            'port': port,
            'python': '',
            'identity': '',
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
        counts[0] = _clamp_int(counts[0] + 1)
        counts[1] = _clamp_int(counts[1] + int(i))
        counts[2] = _clamp_int(counts[2] + int(o))
        counts[3] = _clamp_int(counts[3] + int(r))
        counts[4] = _clamp_int(counts[4] + int(w))
    rows = [[day, app, model, sid, *counts, source_id]
            for (day, app, model, sid, source_id), counts in grouped.items()]
    # Device snapshots retain both immutable CC Switch dates and re-zoneable timestamps.
    for source_id, data in db.execute("""
        select d.source_id, d.data from remote_device_snapshots d
        join remote_sources s on s.id=d.source_id where s.enabled=1
    """):
        rows.extend([*row, source_id] for row in group_days(json.loads(data), zone))
    return rows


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
            counts[i] = _clamp_int(counts[i] + int(n or 0))
    return [[*key,*values] for key,values in grouped.items()]


def load_projects():
    return load_sibling('projects')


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
        create table if not exists tail_cache_evidence(
            tail_id text primary key references tail(id) on delete cascade,
            verified_read integer not null, verified_write integer not null
        );
        create trigger if not exists invalidate_tail_cache after update on tail
        when old.r > 0 or old.w > 0
        begin
            delete from tail_cache_evidence where tail_id=old.id;
        end;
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
    # Preview builds accepted ambiguous writes. Rebuild only derived evidence from
    # readable logs, retaining all usage and the original ledger keys.
    if not db.execute("select 1 from meta where key='cache_evidence_v2'").fetchone():
        with db:
            db.execute('begin immediate')
            if db.execute("insert or ignore into meta values('cache_evidence_v2','1')").rowcount:
                db.execute('delete from tail_cache_evidence')
    synth_row = db.execute("select value from meta where key='claude_synthetic_cleaned'").fetchone()
    if not (synth_row and synth_row[0] == '1'):
        with db:
            db.execute("delete from tail where app='claude' and model='<synthetic>'")
            db.execute("insert or replace into meta values('claude_synthetic_cleaned','1')")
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
        meta = projects.Metadata(db, HOME, OC, labels, run_warnings, extra_agy=extra_agy,
                                 extra_sources=projects.extra_sources(HOME, _AGENT))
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
                db.executemany(
                    """insert into tail(id,t,app,model,sid,i,o,r,w) values(?,?,?,?,?,?,?,?,?)
                       on conflict(id) do update set
                         t=excluded.t, app=excluded.app, model=excluded.model, sid=excluded.sid,
                         i=excluded.i, o=excluded.o, r=excluded.r, w=excluded.w
                       where excluded.t >= tail.t""",
                    b['tail'],
                )
                # Only the winning event gets evidence. A later invalid update clears it via the trigger.
                db.executemany(
                    """insert or replace into tail_cache_evidence
                       select id, ?, ? from tail where id=? and t=?""",
                    ((read, write, key, t) for (key, t), (read, write) in b['cache_checks'].items()),
                )
            if b['legacy_add']:
                db.executemany('insert or replace into codex_legacy values(?,?,?,?,?,?)', b['legacy_add'])
            db.execute('insert or replace into scan_state values(?,?,?,?,?,?,?,?,?,?)', b['state_row'])
            if b['scanned_row']:
                db.executemany('insert or replace into scanned values(?,?)', [b['scanned_row']])
        if pending['tail']:
            db.executemany(
                """insert into tail(id,t,app,model,sid,i,o,r,w) values(?,?,?,?,?,?,?,?,?)
                   on conflict(id) do update set
                     t=excluded.t, app=excluded.app, model=excluded.model, sid=excluded.sid,
                     i=excluded.i, o=excluded.o, r=excluded.r, w=excluded.w
                   where excluded.t >= tail.t""",
                pending['tail'],
            )
        if pending['scanned']:
            db.executemany('insert or replace into scanned values(?,?)', pending['scanned'])
        for app, limit in cut.items():
            db.execute('delete from tail where app=? and t<=?',(app,limit))
        db.executemany('delete from tail where id=?', ((k,) for k in seen))
        db.execute('delete from codex_legacy where tail_id not in (select id from tail)')
        rows = group_days(rows,zone)
        rows.extend(remote_rows(db,seen,zone))
        sources = list_remote_sources(db, zone)
        # Stream both passes inside the same transaction instead of retaining every event in memory.
        tail_rows = group_days(db.execute('select t,app,model,sid,1,i,o,r,w from tail'), zone)
        rows = [[*r[:9], r[9] if len(r)>9 else 'local', False] for r in rows]
        tail_start = len(rows)
        rows.extend([*r[:9], 'local', False] for r in tail_rows)
        if meta is not None:
            db.execute('savepoint attribution')
            try:
                now = int(time.time())
                meta.save(db, now)
                projects.reconcile(db, observed, meta, digest(before), digest(after), now)
                tail = db.execute("""select t.id,t.t,t.app,t.model,t.sid,t.i,t.o,t.r,t.w,
                                            e.verified_read,e.verified_write
                                     from tail t left join tail_cache_evidence e on e.tail_id=t.id
                                     where t.app in ('claude','codebuddy','workbuddy','qoder','codex')""")
                rows, catalog = projects.annotate(db, meta, rows, tail, [], tail_start, zone)
            except Exception:
                db.execute('rollback to attribution')
                run_warnings.add('项目归属暂不可用')
                meta = None
            db.execute('release attribution')
        if meta is None:
            rows = [[*r[:9],r[9] if len(r)>9 else 'local',False,''] for r in rows]
            # Project metadata is optional. Retain verified volume at session granularity.
            verified = group_days(db.execute("""select t.t,t.app,t.model,t.sid,0,0,0,e.verified_read,e.verified_write
                                                from tail_cache_evidence e join tail t on t.id=e.tail_id"""), zone)
            by_session = {tuple(row[:4]): row[7:9] for row in verified}
            for row in rows[tail_start:]:
                row.extend(by_session.get(tuple(row[:4]), ()))
    tools, quotas, gaps = [], [], []
    try:
        directory = load_sibling('agent_catalog')
        recorded = {r[1] for r in rows if r[9] == 'local'}
        tools = directory.command_catalog(HOME, detected, recorded)
        active = directory.quota_providers(HOME, detected, recorded)
        quotas = directory.quota_snapshot(HOME, zone, active=active, cache_path=ROOT / 'quota_cache.json')
        gaps = directory.quota_gaps(quotas, active)
    except (ImportError, OSError, ValueError, OverflowError):
        run_warnings.add('工具目录暂不可用')
    builtin_models, builtin_aliases = load_builtin_prices(run_warnings)
    rates, aliases, canonical = resolve_pricing((r[2] for r in rows), prices, builtin_models, builtin_aliases)
    # Keep fallback separate so unmatched models remain identifiable in Pricing.
    rates['*'] = DEFAULT_RATE
    now = dt.datetime.now(zone)
    print(json.dumps(dict(clock=now.strftime("%H:%M:%S"), today=now.date().isoformat(),
                          rows=rows, projects=catalog, detected=detected, tools=tools, quotas=quotas,
                          quotaGaps=gaps, prices=rates, aliases=aliases,
                          canonicalModels=canonical, sources=sources, warnings=sorted(run_warnings))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(epilog='Read desktop cache only: collect.py --status [--plain | --json]')
    parser.add_argument('zone', nargs='?', default='local')
    parser.add_argument('--no-project-labels', action='store_true')
    args = parser.parse_args()
    main(ZoneInfo(args.zone) if args.zone != 'local' else None, not args.no_project_labels)
