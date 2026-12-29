"""Local usage importer. Never persist prompts, responses, credentials or project paths."""
from contextlib import closing
import datetime as dt
import hashlib
import json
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


def history():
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
            "select session_id,request_id from proxy_request_logs where app_type='claude' and request_id like 'session:%'")]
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


def files():
    for app, pattern in [('codex','.codex/*sessions/*/*/*/*.jsonl'),('codex','.codex/*sessions/*.jsonl'),
                         ('claude','.claude/projects/**/*.jsonl'),('codebuddy','.codebuddy/projects/**/*.jsonl'),
                         ('workbuddy','.workbuddy-ai/projects/**/*.jsonl'),('copilot','.copilot/session-state/*/events.jsonl'),
                         ('gemini','.gemini/tmp/*/chats/session-*.jsonl'),('grokbuild','.grok/sessions/*/*/usage.json')]:
        for path in HOME.glob(pattern):
            yield app,path
    roots = [(HOME, '.gemini/antigravity*/brain/*')]
    extra = os.environ.get('TOKENBAR_AGY_DIR')
    if extra:
        if Path(extra).is_absolute():
            roots.append((Path(extra), '*/brain/*'))
        else:
            warnings.add('Antigravity 额外目录需使用绝对路径')
    for root, pattern in roots:
        for folder in root.glob(pattern):
            log = folder/'.system_generated/logs'
            for path in [log/'transcript_full.jsonl', *log.glob('chunks/transcript_full/*.jsonl')]:
                if path.exists():
                    yield 'agy',path


def scan(db, cut):
    detected = set()
    def add(app, when, session, key, model, *nums):
        t = stamp(when)
        if t <= cut.get(app,0) or not any(nums):
            return
        db.execute('insert or replace into tail values(?,?,?,?,?,?,?,?,?)',
                   (digest(f'{app}:{session}:{key}'),t,app,normalize(model),digest(str(session)),*[int(n or 0) for n in nums]))

    for app,path in files():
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
            db.execute('insert or replace into scanned values(?,?)',(key,stat.st_mtime_ns))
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


def migrate_legacy_gcp(db):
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
            warnings.add('旧 GCP 缓存迁移失败')
    if 'gcp_remote' in tables:
        try:
            for key, t, sid, model, i, o, r, w, app in db.execute('select id,t,sid,model,i,o,r,w,app from gcp_remote'):
                cand = (int(t), str(sid), normalize(str(model)), int(i), int(o), int(r), int(w), str(app))
                if key not in merged or cand[0] >= merged[key][0]:
                    merged[key] = cand
        except (sqlite3.Error, ValueError, TypeError):
            warnings.add('旧 GCP 快照迁移失败')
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


def collect_rows(db, zone):
    db.executescript("""create table if not exists tail(id primary key,t,app,model,sid,i,o,r,w);
        create table if not exists scanned(id primary key,modified);
        create table if not exists baseline(id primary key,data);""")
    ensure_remote_schema(db)
    migrate_legacy_gcp(db)
    saved=db.execute('select data from baseline where id=1').fetchone()
    rows,cut,prices,seen=(json.loads(saved[0])+[[]])[:4] if saved else ([],{}, {},[])
    if CC.exists():
        try:
            current=history()
            if sum(r[4] for r in current[0]) >= sum(r[4] for r in rows):
                rows,cut,prices,seen=current
                db.execute('insert or replace into baseline values(1,?)',(json.dumps(current),))
        except (sqlite3.Error,ValueError):
            warnings.add('CC Switch')
    detected=scan(db,cut)
    for app,limit in cut.items():
        db.execute('delete from tail where app=? and t<=?',(app,limit))
    db.executemany('delete from tail where id=?', ((k,) for k in seen))
    rows = group_days(rows,zone)
    rows.extend(remote_rows(db,seen,zone))
    sources = list_remote_sources(db)
    db.commit()
    rows.extend(group_days(db.execute("select t,app,model,sid,1,i,o,r,w from tail"),zone))
    return rows, detected, prices, sources


def main(zone=None):
    os.umask(0o077)
    ROOT.mkdir(parents=True,exist_ok=True)
    db_path = ROOT/'usage.sqlite'
    with closing(sqlite3.connect(db_path)) as db:
        if os.name == 'posix':
            try:
                os.chmod(db_path, 0o600)
            except OSError:
                pass
        rows, detected, prices, sources = collect_rows(db, zone)
    rates,aliases=resolve_prices((r[2] for r in rows), prices)
    # Keep fallback separate so unmatched models remain identifiable in Pricing.
    rates['*'] = DEFAULT_RATE
    now = dt.datetime.now(zone)
    print(json.dumps(dict(clock=now.strftime("%H:%M:%S"), today=now.date().isoformat(),
                          rows=rows, detected=detected, prices=rates, aliases=aliases,
                          sources=sources, warnings=sorted(warnings))))


if __name__=='__main__':
    main(ZoneInfo(sys.argv[1]) if len(sys.argv)>1 and sys.argv[1] != "local" else None)
