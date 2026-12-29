"""Local usage importer. Never persist prompts, responses, credentials or project paths."""
import argparse
from contextlib import closing
import csv
import datetime as dt
import hashlib
import importlib.util
import json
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


def history(observe=None):
    # Keep daily rollups and unexpired rows from the same SQLite snapshot.
    with closing(readonly(CC)) as db:
        db.execute('begin')
        prices = {k.lower(): list(map(float, v)) for k, _, *v in db.execute('select * from model_pricing')}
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


def resolve_archive_index(warnings_set=None, config=None):
    warn = warnings if warnings_set is None else warnings_set
    if 'TOKENBAR_ARCHIVE_INDEX' in os.environ:
        return _validate_local_abs_path(os.environ['TOKENBAR_ARCHIVE_INDEX'], 'GCP 备份索引需使用绝对路径', warn)
    cfg = _load_sources_config(warn) if config is None else config
    return _validate_local_abs_path(cfg.get('archive_index'), 'GCP 备份索引需使用绝对路径', warn)


def files(extra_agy=_UNSET):
    for app, pattern in [('codex','.codex/*sessions/*/*/*/*.jsonl'),('codex','.codex/*sessions/*.jsonl'),
                         ('claude','.claude/projects/**/*.jsonl'),('codebuddy','.codebuddy/projects/**/*.jsonl'),
                         ('workbuddy','.workbuddy-ai/projects/**/*.jsonl'),('copilot','.copilot/session-state/*/events.jsonl'),
                         ('gemini','.gemini/tmp/*/chats/session-*.jsonl'),('grokbuild','.grok/sessions/*/*/usage.json')]:
        for path in HOME.glob(pattern):
            yield app,path
    roots = [(HOME, '.gemini/antigravity*/brain/*')]
    extra = resolve_agy_dir() if extra_agy is _UNSET else extra_agy
    if extra is not None:
        roots.append((extra, '*/brain/*'))
    for root, pattern in roots:
        for folder in root.glob(pattern):
            log = folder/'.system_generated/logs'
            for path in [log/'transcript_full.jsonl', *log.glob('chunks/transcript_full/*.jsonl')]:
                if path.exists():
                    yield 'agy',path


def scan(db, cut, pending, extra_agy=_UNSET):
    detected = set()
    def add(app, when, session, key, model, *nums):
        t = stamp(when)
        if t <= cut.get(app,0) or not any(nums):
            return
        pending['tail'].append((digest(f'{app}:{session}:{key}'),t,app,normalize(model),
                                digest(str(session)),*[int(n or 0) for n in nums]))

    for app,path in files(extra_agy=extra_agy):
        try:
            stat = path.stat()
            if stat.st_size:
                detected.add(app)
            if stat.st_mtime < cut.get(app,0):
                continue
            key = digest(str(path))
            old = db.execute('select modified from scanned where id=?',(key,)).fetchone()
            if old == (stat.st_mtime_ns,):
                continue
            with path.open('rb') as stream:
                if app == 'grokbuild':
                    data = json.load(stream)
                    for turn in data['turns']:
                        for model,u in turn['modelUsage'].items():
                            read = u.get('cachedReadTokens',0)
                            add(app,turn['endedAt'],data['sessionId'],str(turn['turnNumber'])+model,model,max(0,u['inputTokens']-read),u['outputTokens'],read,u.get('cacheCreationTokens',0))
                else:
                    for line in stream:
                        if app=='codex' and b'token_usage_record' not in line[:180]:
                            continue
                        try:
                            item = event(app,json.loads(line),path)
                            if item:
                                add(app,*item)
                        except json.JSONDecodeError:
                            continue
                        except (KeyError,ValueError,TypeError,AttributeError):
                            warnings.add(app)
            pending['scanned'].append((key, stat.st_mtime_ns))
        except (OSError,ValueError,KeyError,TypeError):
            warnings.add(app)
    if OC.exists():
        try:
            with closing(readonly(OC)) as source:
                detected.add('opencode')
                for sid,key,t,data in source.execute("""select session_id,id,time_created,data from session_message
                    where type in ('assistant','compaction') and time_created>=?""",(cut.get('opencode',0)*1000,)):
                    x=json.loads(data)
                    u=x.get('tokens')
                    if u:
                        cache=u.get('cache') or {}
                        add('opencode',t,sid,key,(x.get('model') or {}).get('id'),u['input'],u['output']+u.get('reasoning',0),cache.get('read'),cache.get('write'))
        except (sqlite3.Error,KeyError,ValueError,TypeError,AttributeError):
            warnings.add('opencode')
    return sorted(detected)


def create_remote_table(db):
    db.execute("create table if not exists gcp_remote(id primary key,t,sid,model,i,o,r,w,app)")


def read_backup(db, index=_UNSET):
    # Only reuse cached data from the explicitly selected index.
    db.execute('create table if not exists gcp_cache(id integer primary key, signature text, data text)')
    create_remote_table(db)
    selected = resolve_archive_index() if index is _UNSET else index
    if selected is None:
        return {}, None, None
    root = selected.parent
    prefix = digest(str(selected)) + ':'
    cached = db.execute('select signature,data from gcp_cache where id=1 and signature like ?', (prefix+'%',)).fetchone()
    try:
        with selected.open(encoding='utf-8-sig',newline='') as stream:
            reader = csv.DictReader(stream, strict=True)
            fields = set(reader.fieldnames or ())
            if not {'path', 'sha256'}.issubset(fields):
                raise ValueError('invalid archive index')
            entries = {}
            for row in reader:
                name = row['path']
                checksum = row['sha256'].lower()
                proj = (row.get('project') or '').strip() if 'project' in fields else ''
                if name in entries:
                    old_sum, old_proj = entries[name]
                    if old_sum != checksum:
                        raise ValueError('conflicting archive checksum')
                    if old_proj != proj:
                        proj = ''
                entries[name] = (checksum, proj)
        if not entries:
            raise ValueError('empty archive index')
        file_list = []
        root_resolved = root.resolve()
        for name, (checksum, proj) in sorted(entries.items()):
            if ntpath.splitdrive(name)[0] or name.startswith(('/', '\\')) or Path(name).is_absolute():
                raise ValueError('unexpected backup path')
            path = (root/name).resolve()
            if root_resolved not in path.parents or path.suffix != '.jsonl':
                raise ValueError('unexpected backup path')
            st = path.stat()
            file_list.append((path, checksum, st.st_size, st.st_mtime_ns, proj))
        usage_sig = prefix + digest(str([(str(p), c, sz, mt) for p, c, sz, mt, _ in file_list]))
        proj_sig = prefix + digest(str([(str(p), c, sz, mt, proj) for p, c, sz, mt, proj in file_list]))
        if not cached or cached[0] != usage_sig:
            fresh = {}
            for path, checksum, *_ in file_list:
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest() != checksum:
                    raise ValueError('archive checksum mismatch')
                for line in raw.splitlines():
                    if not line.strip():
                        continue
                    x = json.loads(line)
                    msg = x.get('message')
                    if x.get('type') != 'assistant' or not isinstance(msg,dict) or not msg.get('usage'):
                        continue
                    if not msg.get('id') or msg.get('model') == '<synthetic>':
                        continue
                    when,sid,key,model,*nums = event('claude',x,path)
                    if not any(nums):
                        continue
                    token_id = digest('claude:'+sid+':'+key)
                    row = [stamp(when),digest(sid),normalize(model),*(n or 0 for n in nums)]
                    # Stream fragments share a message ID. Prefer the final usage snapshot.
                    if token_id not in fresh or row[0] >= fresh[token_id][0]:
                        fresh[token_id] = row
            if cached and not fresh:
                raise ValueError('empty archive')
            update = (usage_sig, json.dumps(fresh))
            events = fresh
        else:
            update = None
            events = json.loads(cached[1])
        return events, update, dict(prefix=prefix, usage_sig=usage_sig, proj_sig=proj_sig, files=file_list, failed=False)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RuntimeError, csv.Error):
        warnings.add('GCP 备份校验失败' + ('，显示缓存' if cached else ''))
        return (json.loads(cached[1]) if cached else {}, None,
                dict(prefix=prefix, usage_sig=cached[0] if cached else '', proj_sig='', files=None, failed=True))


def archive_events(db, index):
    events, update, _ = read_backup(db, index)
    if update:
        db.execute('insert or replace into gcp_cache values(1,?,?)', update)
    return events


def backup_rows(db, seen, zone=None, prepared=None, evidence=None):
    raw = read_backup(db) if prepared is None else prepared
    events, update = raw[0], raw[1]
    if update:
        db.execute('insert or replace into gcp_cache values(1,?,?)', update)
    events = {k: list(v) for k, v in events.items()}
    excluded = set(seen)
    excluded.update(key for key, in db.execute("select id from tail where app in ('claude','agy')"))
    for row in events.values():
        row.append('claude')
    backed = set(events)
    for key,t,sid,model,i,o,r,w,app in db.execute('select * from gcp_remote'):
        if key not in events or t >= events[key][0]:
            remote = [t,sid,model,i,o,r,w,app]
            if events.get(key) != remote:
                backed.discard(key)
            events[key] = remote
    grouped = {}
    for key,(t,sid,model,*nums,app) in events.items():
        if key in excluded:
            continue
        day = dt.datetime.fromtimestamp(t,zone).date().isoformat()
        group = (day,app,model,sid)
        if evidence is not None:
            evidence.append((group, key if key in backed else '', (1,*nums)))
        counts = grouped.setdefault(group,[0]*5)
        for i,n in enumerate([1,*nums]):
            counts[i] += n
    return [[*group,*counts,'gcp'] for group,counts in grouped.items()]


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


def resolve_prices(models, prices):
    rates, aliases = {}, {}
    for model in set(models):
        if any(prices.get(model, [])):
            rates[model] = prices[model]
        else:
            for base in price_candidates(model):
                if any(prices.get(base, [])):
                    rates[model] = prices[base]
                    aliases[model] = base
                    break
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
    with closing(sqlite3.connect(ROOT/'usage.sqlite')) as db:
        snapshot(db, zone, labels)


def snapshot(db, zone, labels):
    db.executescript("""create table if not exists tail(id primary key,t,app,model,sid,i,o,r,w);
        create table if not exists scanned(id primary key,modified);
        create table if not exists baseline(id primary key,data);""")
    if not labels and db.execute("select 1 from sqlite_master where type='table' and name='project_labels'").fetchone():
        with db:
            db.execute('delete from project_labels')
            if db.execute("select 1 from sqlite_master where type='table' and name='project_meta_state'").fetchone():
                db.execute('update project_meta_state set labels_enabled=0')
    config = _load_sources_config(warnings)
    extra_agy = resolve_agy_dir(warnings, config)
    archive_index = resolve_archive_index(warnings, config)
    prepared = read_backup(db, archive_index)
    meta = observed = None
    try:
        projects = load_projects()
        meta = projects.Metadata(db, HOME, OC, labels, warnings, extra_agy=extra_agy, archive=prepared[2])
    except Exception:
        warnings.add('项目元数据不可用')

    def observe(source):
        nonlocal observed
        if meta is not None:
            try:
                observed = projects.capture(source, normalize)
            except Exception:
                warnings.add('项目归档暂不可用')

    saved = db.execute('select data from baseline where id=1').fetchone()
    before = saved[0] if saved else ''
    rows,cut,prices,seen = (json.loads(before)+[[]])[:4] if before else ([],{}, {},[])
    after = before
    if CC.exists():
        try:
            current = history(observe)
            if (sum(r[4] for r in current[0]) >= sum(r[4] for r in rows)
                    and all(current[1].get(app, 0) >= limit for app, limit in cut.items())):
                rows,cut,prices,seen = current
                after = json.dumps(current)
            else:
                observed = None
                warnings.add('CC Switch 快照回退')
        except (sqlite3.Error,ValueError):
            observed = None
            warnings.add('CC Switch')

    # Read external files before taking the cache write lock.
    pending = {'tail': [], 'scanned': []}
    detected = scan(db, cut, pending, extra_agy=extra_agy)
    gcp, catalog = [], {}
    with db:
        db.execute('begin immediate')
        if db.execute('select data from baseline where id=1').fetchone() != saved:
            raise sqlite3.OperationalError('snapshot changed during refresh')
        if after != before:
            db.execute('insert or replace into baseline values(1,?)', (after,))
        db.executemany('insert or replace into tail values(?,?,?,?,?,?,?,?,?)', pending['tail'])
        db.executemany('insert or replace into scanned values(?,?)', pending['scanned'])
        for app, limit in cut.items():
            db.execute('delete from tail where app=? and t<=?',(app,limit))
        db.executemany('delete from tail where id=?', ((k,) for k in seen))
        rows = group_days(rows,zone)
        rows.extend(backup_rows(db,seen,zone,prepared,gcp))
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
                rows, catalog = projects.annotate(db, meta, rows, tail, gcp, tail_start, zone)
            except Exception:
                db.execute('rollback to attribution')
                warnings.add('项目归属暂不可用')
                meta = None
            db.execute('release attribution')
        if meta is None:
            rows = [[*r[:9],r[9] if len(r)>9 else 'local',False,''] for r in rows]
    rates,aliases=resolve_prices((r[2] for r in rows), prices)
    # Keep fallback separate so unmatched models remain identifiable in Pricing.
    rates['*'] = DEFAULT_RATE
    now = dt.datetime.now(zone)
    print(json.dumps(dict(clock=now.strftime("%H:%M:%S"), today=now.date().isoformat(),
                          rows=rows, projects=catalog, detected=detected, prices=rates, aliases=aliases,
                          warnings=sorted(warnings))))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('zone', nargs='?', default='local')
    parser.add_argument('--no-project-labels', action='store_true')
    args = parser.parse_args()
    main(ZoneInfo(args.zone) if args.zone != 'local' else None, not args.no_project_labels)
