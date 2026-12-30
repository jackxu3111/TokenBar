"""Local project attribution. Only anonymous evidence and optional short labels persist."""
from collections import Counter, defaultdict, namedtuple
from contextlib import closing
import csv
import datetime as dt
import hashlib
import hmac
import json
import ntpath
import os
from pathlib import Path
import posixpath
import re
import sqlite3
import sys
import time
import unicodedata
from urllib.parse import unquote, urlsplit

ZERO = (0,) * 5
DAY = 86400


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def pid_for(secret, key):
    return hmac.new(secret, key.encode(), hashlib.sha256).hexdigest()[:16]


def unique(values):
    return next(iter(values)) if len(values) == 1 else ''


def clean_name(name, home):
    if not isinstance(name, str):
        return ''
    name = ''.join(c for c in name if not unicodedata.category(c).startswith('C')).strip()
    users = {home.name, os.getenv('USER'), os.getenv('USERNAME')}
    if (not name or name in ('.', '..', '~') or any(c in name for c in '/\\:@?%#=')
            or any(name.casefold() == u.casefold() or name[:64].casefold() == u.casefold()
                   for u in users if u)
            or re.search(r'(?i)(?:gh[pousr]_|github_pat_|sk-|AKIA|bearer |password|passwd|secret[_.-]|token[=:]|[a-z0-9_-]{40,})', name)):
        return ''
    return name[:64]


def normalize_path(value, home):
    """Return a lexical path or empty. Reject network and device names before any I/O."""
    if not isinstance(value, str) or not value or '\0' in value:
        return ''
    if value.lower().startswith('file:'):
        parts = urlsplit(value)
        if parts.netloc.lower() not in ('', 'localhost') or parts.query or parts.fragment:
            return ''
        value = unquote(parts.path, errors='strict')
        if re.match(r'^/[a-zA-Z]:[/\\]', value):
            value = value[1:]
    path = value.replace('\\', '/')
    if re.match(r'^//\?/[A-Za-z]:/', path):
        path = path[4:]
    if path.startswith('//') or '\0' in path:
        return ''
    if re.match(r'^[A-Za-z]:/', path):
        path = ntpath.normpath(path).replace('\\', '/')
        path = path[0].upper() + path[1:]
        if len(path) <= 3 or ':' in path[2:]:
            return ''
    elif path.startswith('/') and os.name != 'nt':
        path = posixpath.normpath(path)
    else:
        return ''
    probe = path.casefold() + '/'
    anchor = home.as_posix().rstrip('/').casefold()
    if path == '/' or probe == anchor + '/' or probe.startswith(('/network/', '/net/')):
        return ''
    if any(x in probe for x in ('/orca/chat-scratch/', '/.codex/.tmp/', '/appdata/local/temp/')):
        return ''
    # A relocated home (including a sandbox) can itself live under a temp prefix.
    if not probe.startswith(anchor + '/') and probe.startswith((
            '/tmp/', '/private/tmp/', '/var/folders/', '/private/var/folders/', '/net/')):
        return ''
    return path


def remote_id(url):
    if not isinstance(url, str) or re.search(r'[\s\\]', url):
        return ''
    if '://' not in url:
        m = re.fullmatch(r'(?:[^/@]+@)?([^/:]+):(.+)', url)
        if not m or len(m[1]) == 1:
            return ''
        url = 'ssh://' + m[1] + '/' + m[2]
    try:
        u = urlsplit(url)
        default = {'ssh': 22, 'https': 443, 'http': 80, 'git': 9418}
        if u.scheme not in default or not u.hostname:
            return ''
        host = u.hostname.lower()
        if u.port and u.port != default[u.scheme]:
            host += ':' + str(u.port)
        path = re.sub(r'\.git$', '', u.path.strip('/'))
        if any(x in ('', '.', '..') for x in path.split('/')):
            return ''
        if host in ('github.com', 'bitbucket.org'):
            path = path.lower()
        return host + '/' + path
    except ValueError:
        return ''


def local_file(path):
    if str(path).replace('\\', '/').startswith(('//', '/net/', '/Network/')):
        return False
    # Reject network drives and links/reparse points before following a Git pointer.
    if os.name == 'nt':
        import ctypes
        if not re.fullmatch('[a-zA-Z]:', path.drive) or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            return False
    for part in (*reversed(path.parents), path):
        try:
            st = part.lstat()
        except FileNotFoundError:
            return False
        if (getattr(st, 'st_file_attributes', 0) & 1024 or
                (st.st_mode & 0o170000) == 0o120000 and str(part) not in ('/tmp', '/var')):
            return False
    return True


def git_pointer(base, value):
    raw = value.strip().replace('\\', '/')
    if not raw or raw.startswith('//') or (os.name != 'nt' and ntpath.splitdrive(raw)[0]):
        raise ValueError('nonlocal Git pointer')
    target = Path(os.path.abspath(base / raw))
    if not local_file(target):
        raise ValueError('invalid gitdir')
    return target


def git_origin(common):
    config = common / 'config'
    if not local_file(config) or not config.is_file():
        return '', False
    urls, origin = [], False
    with config.open(encoding='utf-8-sig') as f:
        for line in f:
            line = line.strip()
            if re.match(r'(?i)^\[include(?:if)?\b|^(?:push)?insteadof\b', line):
                return '', True
            if line.startswith('['):
                origin = bool(re.fullmatch(r'\[remote\s+"origin"\]', line))
            elif origin and re.match(r'(?i)^url\s*=', line):
                urls.append(remote_id(line.split('=', 1)[1].strip().strip('"')))
    return (urls[0], not urls[0]) if len(urls) == 1 else ('', bool(urls))


def identity(path, origin=''):
    remote = remote_id(origin)
    label = path.rsplit('/', 1)[-1]
    if path.startswith(('//', '\\\\')):
        raise ValueError('nonlocal project')
    if (os.name == 'nt') == bool(ntpath.splitdrive(path)[0]):
        folder = Path(path)
        if local_file(folder):
            folder = folder.resolve()
            path = str(folder)
            for root in (folder, *folder.parents):
                git = root / '.git'
                if not local_file(git):
                    continue
                common = git
                if git.is_file():
                    line = git.read_text(encoding='utf-8').strip()
                    if not line.startswith('gitdir:'):
                        break
                    try:
                        common = git_pointer(root, line[7:])
                        pointer = common / 'commondir'
                        if local_file(pointer):
                            common = git_pointer(common, pointer.read_text(encoding='utf-8'))
                    except (ValueError, OSError):
                        # A moved worktree must not inherit an unrelated outer repository.
                        break
                disk, ambiguous = git_origin(common)
                if not ambiguous and disk and (not remote or remote == disk):
                    return 'remote:' + disk, root.name, 'git'
                return 'common:' + os.path.normcase(str(common)), root.name, 'git'
    if remote:
        return 'remote:' + remote, label, 'git'
    return 'dir:' + os.path.normcase(path), label, 'dir'


def fingerprint(path):
    st = path.stat()
    try:
        wal = Path(str(path) + '-wal').stat()
        side = (1, wal.st_size, wal.st_mtime_ns, str(wal.st_ino))
    except FileNotFoundError:
        side = (0, 0, 0, 0)
    return (st.st_size, st.st_mtime_ns, str(st.st_ino), *side)


def source_fingerprint(path, reader):
    fp = fingerprint(path)
    if reader == gemini:
        root = path.parent.parent / '.project_root'
        return (*fp[:3], 0, 0, 0, digest(str(fingerprint(root)[:3])))
    return fp


def read_db(path, query):
    def read(uri):
        with closing(sqlite3.connect(uri, uri=True, timeout=.05)) as source:
            source.execute('begin')
            sql = query(source) if callable(query) else query
            return source.execute(sql).fetchall()

    uri = path.as_uri() + '?mode=ro'
    try:
        return read(uri)
    except sqlite3.OperationalError as error:
        # A rollback-journal writer can hold a lock without any WAL. Immutable
        # would bypass it. Python 3.9 only exposes the SQLite error text.
        if str(error).lower().startswith(('database is locked', 'database is busy',
                                          'database table is locked', 'database schema is locked')):
            raise
        # Some closed WAL databases cannot open read-only without their sidecars.
        # Immutable reads ignore WAL frames, so never use one with pending data.
        wal = Path(str(path) + '-wal')
        if wal.exists() and wal.stat().st_size:
            raise
        return read(uri + '&immutable=1')


def json_lines(path, deadline, markers=(), prefix=-1, skip=None):
    with path.open('rb', buffering=256*1024) as f:
        while line := f.readline(prefix):
            if time.monotonic() > deadline:
                raise TimeoutError
            if markers and not any(m in line for m in markers):
                # Drain long tool outputs without constructing or searching the whole line.
                while prefix > 0 and line and not line.endswith(b'\n'):
                    line = f.readline(256*1024)
                continue
            if prefix > 0 and not line.endswith(b'\n'):
                line += f.readline()
            if skip and skip(line):
                continue
            try:
                obj = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(obj, dict):
                yield obj


def codex_db(path, deadline):
    for sid, cwd, origin in read_db(path, 'select id,cwd,git_origin_url from threads'):
        yield sid, cwd, origin, None, ()


def codex_log(path, deadline):
    match = re.search(r'([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})$', path.stem)
    sid = match[1] if match else None
    origin = None
    for obj in json_lines(path, deadline, (b'session_meta', b'turn_context'), prefix=220):
        data = obj.get('payload') or {}
        if obj.get('type') == 'session_meta':
            sid = data.get('id') or data.get('thread_id') or sid
            origin = (data.get('git') or obj.get('git') or {}).get('repository_url')
        if obj.get('type') in ('session_meta', 'turn_context') and data.get('cwd'):
            yield sid or data.get('thread_id') or path.stem, data['cwd'], origin, None, ()


CHAT_KEYS = re.compile(br'"(?:usage|cwd|sessionId)"')


def chat_log(path, deadline, *, qoder=False):
    last = None

    def repeated(line):
        # Only a compact, unambiguous repeat for this exact session is redundant.
        # A third matching key means usage, a nested field or a duplicate key.
        if not last or cwd_marker not in line or sid_marker not in line:
            return False
        keys = CHAT_KEYS.finditer(line)
        next(keys)
        next(keys)
        return next(keys, None) is None

    for obj in json_lines(path, deadline, (b'"cwd"',), skip=repeated):
        if not obj.get('cwd'):
            continue
        sid = obj.get('sessionId') or path.stem
        if last != (sid, obj['cwd']):
            last = sid, obj['cwd']
            sid_marker = b'"sessionId":' + json.dumps(sid, ensure_ascii=False).encode()
            cwd_marker = b'"cwd":' + json.dumps(obj['cwd'], ensure_ascii=False).encode()
        msg = obj.get('message')
        mid = msg.get('id') if isinstance(msg, dict) else None
        if qoder and not mid and isinstance(msg, dict) and isinstance(msg.get('usage'), dict):
            mid = msg['usage'].get('request_id') or obj.get('uuid')
        meta = obj.get('providerData') or {}
        if not mid and meta.get('messageId'):
            mid = str(meta['messageId']) + ':' + str(meta.get('stepSeq'))
        yield sid, obj['cwd'], '', mid, ()


def qoder_log(path, deadline):
    return chat_log(path, deadline, qoder=True)


def opencode(path, deadline):
    rows = read_db(path, """select s.id,s.directory,s.project_id,p.worktree,p.vcs
                           from session_v2 s left join project p on s.project_id=p.id""")
    for sid, cwd, key, tree, vcs in rows:
        alias = (key, tree) if key and key != 'global' and vcs == 'git' and tree else ()
        if cwd or alias:
            yield sid, cwd or tree, '', None, alias


def agy(path, deadline):
    def query(source):
        columns = {r[1] for r in source.execute('pragma table_info(conversation_summaries)')}
        relations = [key if key in columns else "''"
                     for key in ('parent_conversation_id', 'spawner_conversation_id')]
        return 'select conversation_id,workspace_uris,' + ','.join(relations) + ' from conversation_summaries'

    for sid, workspaces, parent, spawner in read_db(path, query):
        uris = json.loads(workspaces or '[]')
        if not isinstance(uris, list):
            raise ValueError
        for uri in uris or ['']:
            yield sid, uri, '', None, (parent, spawner)


def copilot(path, deadline):
    fields = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        key, _, value = line.partition(':')
        if key in ('git_root', 'cwd'):
            value = value.strip()
            if value.startswith('"'):
                value = json.loads(value)
            fields[key] = value.strip("'")
    yield path.parent.name, fields.get('git_root') or fields.get('cwd'), '', None, ()


def grok(path, deadline):
    obj = json.loads(path.read_bytes())
    cwd = obj.get('git_root_dir') or obj.get('working_directory')
    remotes = obj.get('git_remotes') or {}
    if isinstance(remotes, dict):
        origin = remotes.get('origin')
    else:
        urls = [r.get('url') for r in remotes if isinstance(r, dict) and r.get('name') == 'origin']
        origin = urls[0] if len(urls) == 1 else ''
    if cwd:
        yield obj.get('sessionId') or path.parent.name, cwd, origin, None, ()


def gemini(path, deadline):
    root = (path.parent.parent / '.project_root').read_text(encoding='utf-8-sig').strip()
    first = next(json_lines(path, deadline), {})
    for sid in {path.stem, first.get('sessionId')} - {None}:
        yield sid, root, '', None, ()


def archive_rows(archive, deadline):
    # Track winning timestamp per message ID so equal-timestamp conflicts stay unassigned.
    winners = {}
    for path, checksum, _size, _mtime, proj in archive['files']:
        if not proj:
            continue
        if time.monotonic() > deadline:
            raise TimeoutError
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != checksum:
            raise ValueError('archive checksum mismatch')
        for line in raw.splitlines():
            if time.monotonic() > deadline:
                raise TimeoutError
            if not line.strip() or b'"usage"' not in line:
                continue
            try:
                obj = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            msg = obj.get('message')
            if (not isinstance(obj, dict) or obj.get('type') != 'assistant'
                    or not isinstance(msg, dict) or not msg.get('usage')
                    or not msg.get('id') or msg.get('model') == '<synthetic>'):
                continue
            sid = obj.get('sessionId') or path.stem
            when = obj.get('timestamp')
            try:
                ts = (int(dt.datetime.fromisoformat(when.replace('Z', '+00:00')).timestamp())
                      if isinstance(when, str) else int(when / 1000 if when > 10**11 else when))
            except (TypeError, ValueError, OverflowError):
                continue
            token_id = digest(f'claude:{sid}:{msg["id"]}')
            prev = winners.get(token_id)
            if prev is None or ts > prev[0]:
                winners[token_id] = (ts, proj)
            elif ts == prev[0] and prev[1] != proj:
                winners[token_id] = (ts, '')
    for token_id, (_, proj) in winners.items():
        if proj:
            yield token_id, proj


SCHEMA = """
create table if not exists project_kv(key text primary key,value);
create table if not exists project_meta_state(id integer primary key, labels_enabled, gen, baseline_hash);
create table if not exists project_labels(pid text primary key, short_name, kind, updated_at);
create table if not exists meta_scanned(id text primary key,size,mtime_ns,inode,wal_exists,wal_size,
    wal_mtime_ns,wal_inode,contribution_json);
create table if not exists cc_req_evidence(gen,req_digest,t,bucket_key,orig_app,norm_model,
    orig_sid_digest,msg_key_digest,cnt,i,o,r,w,pid,first_gone_at,matched_date,matched_bucket,
    retry_after default 0,retry_count default 0,primary key(gen,req_digest));
create table if not exists cc_prev_rollups(date,bucket_key,cnt,i,o,r,w,frozen default 0,
    primary key(date,bucket_key));
create table if not exists cc_confirmed_shards(date,bucket_key,tier,pid,cnt,i,o,r,w,app,model,
    primary key(date,bucket_key,tier,pid));
"""


def pi_log(path, deadline):
    for obj in json_lines(path, deadline, (b'"cwd"',)):
        if obj.get('type') == 'session' and obj.get('cwd'):
            yield obj.get('id') or path.stem, obj['cwd'], '', None, ()
            return


def zcode_sessions(path, deadline):
    for sid, cwd in read_db(path, 'select id,directory from session'):
        if cwd:
            yield sid, cwd, '', None, ()


def minimax_sessions(path, deadline):
    for sid, cwd in read_db(path, 'select session_id,workspace_dir from local_runtime_sessions'):
        if cwd:
            yield sid, cwd, '', None, ()


def extra_sources(home, agent):
    def muse_log(path, deadline):
        markers = (b'runtime.session.metadata', b'runtime.session.route_facts')
        for obj in json_lines(path, deadline, markers):
            for entry in agent.muse_records(obj):
                kind = entry.get('payload_type')
                if kind in ('runtime.session.metadata', 'runtime.session.route_facts'):
                    info = entry['payload']['record']
                    cwd = info.get('workspace_root') or info.get('cwd')
                    if cwd:
                        yield agent.muse_session(path), cwd, '', None, ()
                        return

    def vibe_log(path, deadline):
        sid, _, _, cwd, *_ = agent.vibe_summary(json.loads(path.read_bytes()))
        if cwd:
            yield sid, cwd, '', None, ()

    readers = {'muse': muse_log, 'mistral-vibe': vibe_log}
    for app, pattern in agent.SESSION_LOGS:
        reader = pi_log if app in agent.PI_AGENTS else readers.get(app)
        if reader:
            for path in sorted(home.glob(pattern)):
                if not path.is_symlink() and path.is_file():
                    yield app, path, reader
    db_readers = {'zcode': zcode_sessions, 'minimax-code': minimax_sessions}
    for app, path, _ in agent.usage_databases(home):
        yield app, path, db_readers[app]


def sources(home, oc, extra_agy=None):
    if oc.exists():
        yield 'opencode', oc, opencode
    entries = [
        ('codex', home, '.codex/state_*.sqlite', codex_db),
        ('agy', home, '.gemini/antigravity*/conversation_summaries.db', agy),
    ]
    if extra_agy is not None:
        entries.append(('agy', extra_agy, '*/conversation_summaries.db', agy))
    entries.extend([
        ('copilot', home, '.copilot/session-state/*/workspace.yaml', copilot),
        ('grokbuild', home, '.grok/sessions/*/*/summary.json', grok),
        ('grokbuild', home, '.grok/sessions/*/*/prompt_context.json', grok),
        ('gemini', home, '.gemini/tmp/*/chats/session-*.jsonl', gemini),
        ('claude', home, '.claude/projects/**/*.jsonl', chat_log),
        ('codebuddy', home, '.codebuddy/projects/**/*.jsonl', chat_log),
        ('workbuddy', home, '.workbuddy-ai/projects/**/*.jsonl', chat_log),
        ('qoder', home, '.qoder/projects/**/*.jsonl', qoder_log),
        ('qoder', home, '.qoder-cn/projects/**/*.jsonl', qoder_log),
        ('codex', home, '.codex/*sessions/**/*.jsonl', codex_log),
    ])
    for app, base, pattern, reader in entries:
        for path in sorted(base.glob(pattern)):
            if app == 'qoder' and (path.is_symlink() or not path.is_file()):
                continue
            yield app, path, reader


class Metadata:
    def __init__(self, db, home, oc, labels, warnings, extra_agy=None, archive=None, extra_sources=()):
        db.executescript(SCHEMA)
        with db:
            db.execute("insert or ignore into project_kv values('pid_secret',?)", (os.urandom(32),))
            db.execute("insert or ignore into project_meta_state values(1,?,1,'')", (labels,))
            previous = db.execute('select labels_enabled from project_meta_state').fetchone()[0]
            db.execute('update project_meta_state set labels_enabled=? where id=1', (labels,))
            if not labels:
                db.execute('delete from project_labels')
        self.secret = db.execute("select value from project_kv where key='pid_secret'").fetchone()[0]
        self.home = home
        self.labels = labels
        self.names = {}
        self.kinds = {}
        self.paths = {}
        self.folders = {}
        self.updates = []
        self.sessions = defaultdict(set)
        self.messages = defaultdict(set)
        self.parents = defaultdict(set)
        self.deadline = time.monotonic() + (1.2 if labels else .35)
        cached = {k: (tuple(fp), json.loads(data)) for k, *fp, data in db.execute('select * from meta_scanned')}
        self.cursor = ''
        known_labels = {pid for pid, in db.execute('select pid from project_labels')}
        active_archive_key = None
        if archive:
            archive_key = pid_for(self.secret, 'gcp-archive:' + archive['prefix'])
            if archive.get('failed'):
                if (archive_key in cached and archive.get('usage_sig')
                        and cached[archive_key][0][2] == archive['usage_sig']):
                    active_archive_key = archive_key
            elif archive.get('files'):
                try:
                    fp = (len(archive['files']), 0, archive['usage_sig'], 0, 0, 0, archive['proj_sig'])
                    unchanged = archive_key in cached and cached[archive_key][0] == fp
                    missing = None
                    if unchanged:
                        missing = {r[3] for r in cached[archive_key][1] if r[3] and r[3] not in self.names
                                   and not (labels and previous and r[3] in known_labels)}
                    if not unchanged or missing:
                        if time.monotonic() >= self.deadline:
                            raise TimeoutError
                        rows = set()
                        for token_id, cwd in archive_rows(archive, self.deadline):
                            label = clean_name(cwd, self.home)
                            if not label:
                                continue
                            pid = pid_for(self.secret, 'gcp:' + cwd)
                            self.names[pid] = label
                            if missing is not None:
                                missing.discard(pid)
                                if not missing:
                                    break
                                continue
                            rows.add(('gcp', '', token_id, pid, 'gcp', (), False))
                        if not unchanged:
                            data = sorted(rows)
                            cached[archive_key] = fp, data
                            self.updates.append((archive_key, *fp, json.dumps(data, separators=(',', ':'))))
                    active_archive_key = archive_key
                except TimeoutError:
                    if labels:
                        warnings.add('项目元数据稍后重试')
                    if (archive_key in cached and archive.get('usage_sig')
                            and cached[archive_key][0][2] == archive['usage_sig']):
                        active_archive_key = archive_key
                except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
                    warnings.add('项目元数据 gcp')
                    if (archive_key in cached and archive.get('usage_sig')
                            and cached[archive_key][0][2] == archive['usage_sig']):
                        active_archive_key = archive_key
        candidates = list(sources(home, oc, extra_agy=extra_agy))
        candidates.extend(extra_sources)
        if candidates:
            # Carry a hashed cursor past oversized or locked inputs, including in privacy mode.
            saved = db.execute("select value from project_kv where key='label_cursor'").fetchone()
            if saved and saved[0]:
                start = next((i for i, (_, path, _) in enumerate(candidates)
                              if pid_for(self.secret, str(path)) == saved[0]), 0)
                candidates = candidates[start:] + candidates[:start]
        if not labels:
            # Resume in cursor order within each class. A large log should never
            # block all the inexpensive name lookups on the next refresh.
            candidates.sort(key=lambda item: item[2] in (chat_log, qoder_log, codex_log))
        for app, path, reader in candidates:
            key = pid_for(self.secret, str(path))
            try:
                fp = source_fingerprint(path, reader)
                unchanged = key in cached and cached[key][0] == fp
                missing = None
                if unchanged:
                    missing = {r[3] for r in cached[key][1] if r[3] and r[3] not in self.names
                               and not (labels and previous and r[3] in known_labels)}
                    if not missing:
                        continue
                if time.monotonic() >= self.deadline:
                    raise TimeoutError
                data = self.contribution(app, path, reader, missing)
                if source_fingerprint(path, reader) != fp:
                    raise OSError
                if unchanged:
                    # A label-only pass may stop early. Never replace full evidence with it.
                    continue
                cached[key] = fp, data
                self.updates.append((key, *fp, json.dumps(data, separators=(',', ':'))))
            except TimeoutError:
                self.cursor = key
                if labels:
                    warnings.add('项目元数据稍后重试')
                break
            except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, AttributeError,
                    OverflowError, RecursionError, csv.Error):
                warnings.add('项目元数据 ' + app)
        # Preserve evidence for deleted files. A refreshed file replaces only its own contribution.
        # Archive evidence is strictly scoped to the active archive index.
        fallback = defaultdict(set)
        for cache_key, (_, data) in cached.items():
            for app, sid, msg, pid, kind, parents, secondary in data:
                if app == 'gcp' and cache_key != active_archive_key:
                    continue
                if pid:
                    self.kinds[pid] = kind
                    (fallback if secondary else self.sessions)[app, sid].add(pid)
                    if msg:
                        self.messages[app, msg].add(pid)
                if parents:
                    self.parents[sid].update(parents)
        for key, values in fallback.items():
            if not self.sessions[key]:
                self.sessions[key] = values

    def contribution(self, app, path, reader, missing=None):
        rows = set()
        # An OpenCode root commit is useful only inside this database and with a
        # single verified Git root. Never promote a bare commit to a global PID.
        anchors, candidates = defaultdict(set), {}
        for sid, cwd, origin, mid, parents in reader(path, self.deadline):
            if not sid:
                continue
            if time.monotonic() > self.deadline:
                raise TimeoutError
            if app == 'gcp':
                label = clean_name(cwd, self.home)
                if not label:
                    continue
                pid, kind = pid_for(self.secret, 'gcp:' + cwd), 'gcp'
                self.names[pid] = label
            else:
                if cwd not in self.folders:
                    self.folders[cwd] = normalize_path(cwd, self.home)
                folder = self.folders[cwd]
                pid = kind = ''
                if folder:
                    cache_key = (folder, remote_id(origin))
                    if cache_key not in self.paths:
                        key, name, kind = identity(folder, origin)
                        pid = pid_for(self.secret, key)
                        self.paths[cache_key] = pid, kind
                        self.names.setdefault(pid, clean_name(name, self.home))
                    pid, kind = self.paths[cache_key]
            if missing is not None:
                missing.discard(pid)
                if not missing:
                    break
                continue
            if app == 'opencode' and parents:
                alias, worktree = parents
                if kind == 'git':
                    anchors[alias].add(pid)
                    if folder == normalize_path(worktree, self.home):
                        candidates[alias] = pid
                parents = (alias,)
            prefix = 'claude' if app == 'gcp' else app
            msg = digest(f'{prefix}:{sid}:{mid}') if mid else ''
            secondary = reader == codex_log or path.name == 'prompt_context.json'
            if app == 'opencode' and parents and kind == 'dir' and not local_file(Path(folder)):
                # A missing workspace can use an unambiguous alias only when the
                # project table's worktree is itself corroborated by a session.
                secondary = True
            rows.add((app, digest(str(sid)), msg, pid, kind, tuple(digest(x) for x in parents if x), secondary))
        if app == 'opencode':
            aliases = {digest(k): v for k, v in candidates.items() if anchors[k] == {v}}
            result = []
            for _, sid, msg, pid, kind, ids, missing in rows:
                if missing and ids and ids[0] in aliases:
                    pid, kind = aliases[ids[0]], 'git'
                result.append((app, sid, msg, pid, kind, (), False))
            return sorted(result)
        return sorted(rows)

    def lookup(self, app, sid, msg=''):
        if msg and (app, msg) in self.messages:
            return unique(self.messages[app, msg])
        if app == 'gcp':
            return ''
        for _ in range(12):
            if (app, sid) in self.sessions:
                return unique(self.sessions[app, sid])
            if app != 'agy' or not sid:
                return ''
            sid = unique(self.parents.get(sid, ()))
        return ''

    def save(self, db, now):
        db.execute("insert or replace into project_kv values('label_cursor',?)", (self.cursor,))
        db.executemany('insert or replace into meta_scanned values(?,?,?,?,?,?,?,?,?)', self.updates)
        if self.labels and db.execute('select labels_enabled from project_meta_state').fetchone()[0]:
            db.executemany('insert or replace into project_labels values(?,?,?,?)',
                           ((p, s, self.kinds[p], now) for p, s in self.names.items() if p in self.kinds))
            for pid, name, kind, _ in db.execute('select * from project_labels'):
                self.names.setdefault(pid, clean_name(name, self.home))
                self.kinds.setdefault(pid, kind)

    def display(self, rows):
        keys = {r[11] for r in rows if r[11]}
        counts = Counter(key[:n] for key in keys for n in range(4, 17, 2))
        return {key: dict(name=self.names.get(key, ''), kind=self.kinds.get(key, 'dir'),
                          code=next(key[:n] for n in range(4, 17, 2) if counts[key[:n]] == 1))
                for key in sorted(keys)}


# CC observations are read in history()'s transaction. No raw keys cross this boundary.
def capture(source, normalize):
    buckets = {}
    active, rollups = {}, {}
    for daily in (True, False):
        fields = 'date,request_count' if daily else 'created_at,request_id,session_id'
        table = 'usage_daily_rollups' if daily else 'proxy_request_logs'
        for app, provider, model, request, pricing, i, o, r, w, t, *rest in source.execute(f"""
                select app_type,provider_id,model,coalesce(request_model,''),coalesce(pricing_model,''),
                case when input_token_semantics=1 then max(0,input_tokens-cache_read_tokens)
                else input_tokens end,output_tokens,cache_read_tokens,cache_creation_tokens,{fields}
                from {table}"""):
            key = (app, provider, model, request, pricing)
            if key not in buckets:
                buckets[key] = digest(json.dumps(key)), normalize(model)
            bucket, norm = buckets[key]
            if daily:
                rollups[t, bucket] = (rest[0], i, o, r, w)
            else:
                req, sid = rest
                msg = digest(f'{app}:{sid}:{req[8:]}') if sid and req.startswith('session:') else ''
                active[digest(req)] = (t, bucket, app, norm, digest(sid) if sid else '', msg, 1, i, o, r, w)
    return active, rollups


def plus(a, b):
    return tuple(x + y for x, y in zip(a, b))


def minus(a, b):
    return tuple(x - y for x, y in zip(a, b))


def tier(app, model, nums):
    return False


def match_dates(changes, gone):
    """Pair whole batches in timestamp order. Never search subsets for a coincidental sum."""
    events = sorted(gone, key=lambda e: e[1])
    if any(min(delta) < 0 or not delta[0] for _, delta in changes):
        return None
    if sum(delta[0] for _, delta in changes) != len(events):
        return None
    matches = []
    start = 0
    for day, delta in sorted(changes):
        end = start + delta[0]
        if end < len(events) and events[end-1][1] == events[end][1]:
            return None
        total = ZERO
        midnight = dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc).timestamp()
        for req, timestamp, nums in events[start:end]:
            # Local midnight anywhere in UTC-12 .. UTC+14. Never use the reporting zone.
            if not midnight - 14*3600 <= timestamp < midnight + 36*3600:
                return None
            total = plus(total, nums)
            matches.append((day, req))
        if total != delta:
            return None
        start = end
    return matches


# First eleven fields match the ungrouped CC facts emitted by capture().
Evidence = namedtuple('Evidence', 't bucket app model sid msg cnt i o r w pid gone date matched retry tries')


def reconcile(db, observed, meta, before, after, now):
    """Advance only an accepted source generation. A matched request is never counted again."""
    gen, stored = db.execute('select gen,baseline_hash from project_meta_state where id=1').fetchone()
    if stored and (stored != before or (observed is None and before != after)):
        gen += 1
        for table in ('cc_req_evidence', 'cc_prev_rollups', 'cc_confirmed_shards'):
            db.execute('delete from ' + table)
        db.execute("delete from project_kv where key like 'spent:%'")
        stored = ''
    # An unchanged offline baseline may still use previously verified evidence.
    db.execute('update project_meta_state set gen=?,baseline_hash=? where id=1', (gen, after))
    if observed is None:
        return
    active, current = observed
    previous, frozen = {}, set()
    for day, key, *nums, blocked in db.execute('select * from cc_prev_rollups'):
        previous[day, key] = tuple(nums)
        if blocked:
            frozen.add((day, key))

    # Keep only small hashed tombstones for confirmed requests, so replays invalidate the old bucket.
    for name, value in db.execute("select key,value from project_kv where key like 'spent:%'"):
        if name[6:] in active:
            frozen.add(tuple(json.loads(value)))
    old = {req: Evidence(*row) for _, req, *row in db.execute('select * from cc_req_evidence')}
    upserts = []
    for req, facts in active.items():
        prior = old.pop(req, None)
        if prior and prior.gone is not None:
            if prior.date:
                frozen.add((prior.date, prior.matched))
            else:
                frozen.update(k for k in current if k[1] == prior.bucket)
        pid = meta.lookup(facts[2], facts[4], facts[5])
        if not prior or prior[:11] != facts or prior.pid != pid or prior.gone is not None:
            upserts.append((gen, req, *facts, pid))
    db.executemany("""insert or replace into cc_req_evidence
        (gen,req_digest,t,bucket_key,orig_app,norm_model,orig_sid_digest,msg_key_digest,cnt,i,o,r,w,pid)
        values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", upserts)

    gone = defaultdict(list)
    for req, row in old.items():
        if row.gone is None:
            old[req] = row._replace(gone=now)
            db.execute('update cc_req_evidence set first_gone_at=? where gen=? and req_digest=?',
                       (now, gen, req))
        if not row.date:
            gone[row.bucket].append((req, row.t, row[6:11]))

    changes = defaultdict(list)
    if stored:
        for day, key in previous.keys() | current.keys():
            delta = minus(current.get((day, key), ZERO), previous.get((day, key), ZERO))
            if any(delta):
                changes[key].append((day, delta))
    for key, deltas in changes.items():
        matches = match_dates(deltas, gone[key])
        if matches is None:
            frozen.update((day, key) for day, _ in deltas)
            continue
        for day, req in matches:
            old[req] = old[req]._replace(date=day, matched=key, gone=now)
            db.execute("""update cc_req_evidence set matched_date=?,matched_bucket=?,first_gone_at=?
                          where gen=? and req_digest=?""", (day, key, now, gen, req))


    for day, key in frozen:
        db.execute('delete from cc_confirmed_shards where date=? and bucket_key=?', (day, key))
    db.execute('delete from cc_prev_rollups')
    db.executemany('insert into cc_prev_rollups values(?,?,?,?,?,?,?,?)',
                   ((d, k, *n, (d, k) in frozen) for (d, k), n in current.items()))
    for req, row in old.items():
        nums = row[6:11]
        pid = row.pid
        if now - row.gone < 90*DAY:
            if (not pid and now >= row.retry) or meta.updates:
                pid = meta.lookup(row.app, row.sid, row.msg)
                delay = 0 if row.tries < 3 else min(DAY, 120 * 2**min(row.tries-3, 10))
                db.execute("""update cc_req_evidence set pid=?,retry_after=?,retry_count=?
                              where gen=? and req_digest=?""", (pid, now+delay, row.tries+1, gen, req))
            if (not pid or not row.date or (row.date, row.bucket) in frozen
                    or (row.date, row.bucket) not in current):
                continue
            db.execute("""insert into cc_confirmed_shards values(?,?,?,?,?,?,?,?,?,?,?)
                          on conflict(date,bucket_key,tier,pid) do update set
                          cnt=cnt+excluded.cnt,i=i+excluded.i,o=o+excluded.o,r=r+excluded.r,w=w+excluded.w""",
                       (row.date, row.matched, tier(row.app, row.model, nums), pid, *nums, row.app, row.model))
            db.execute('insert or replace into project_kv values(?,?)',
                       ('spent:' + req, json.dumps([row.date, row.matched])))
        db.execute('delete from cc_req_evidence where gen=? and req_digest=?', (gen, req))


def split(row, parts, residual=False):
    """B1. The original accounting row owns all dimensions, including its session and price tier."""
    unknown = [*row, '']
    if not parts or any(not re.fullmatch('[0-9a-f]{16}', p) for p in parts if p):
        return [unknown]
    total = ZERO
    for nums in parts.values():
        if len(nums) != 5 or min(nums) < 0:
            return [unknown]
        total = plus(total, nums)
    left = minus(row[4:9], total)
    chunks = [[*row[:4], *nums, *row[9:11], p] for p, nums in sorted(parts.items())]
    if any(left):
        if not residual or min(left) < 0 or left[0] == 0:
            return [unknown]
        chunks.append([*row[:4], *left, *row[9:11], ''])
    return chunks


def annotate(db, meta, rows, tail, gcp, tail_start, zone):
    # Keep the source of local rows distinct when tail and baseline share a reporting day.
    parts = defaultdict(dict)
    verified = {}

    def add(origin, day, app, model, sid, long, pid, nums):
        group = parts[origin, day, app, model, sid, bool(long)]
        group[pid] = plus(group.get(pid, ZERO), nums)

    for day, key, long, pid, *nums, app, model in db.execute('select * from cc_confirmed_shards'):
        add('archive', day, app, model, '', False, pid, nums)
    for t, app, model, sid, pid, *nums in db.execute("""select t,orig_app,norm_model,orig_sid_digest,
            pid,cnt,i,o,r,w from cc_req_evidence where first_gone_at is null"""):
        if sid and app in ('claude','codebuddy','workbuddy','qoder'):
            day = dt.datetime.fromtimestamp(t, zone).date().isoformat()
            add('cc', day, app, model, sid, False, pid, nums)
    for event in tail:
        key, t, app, model, sid = event[:5]
        by_message = app in ('claude','codebuddy','workbuddy','qoder')
        checked = len(event) >= 11 and event[9] is not None
        if by_message or checked:
            day = dt.datetime.fromtimestamp(t, zone).date().isoformat()
            pid = meta.lookup(app, sid, key if by_message else '')
            if by_message:
                add('tail', day, app, model, sid, False, pid, (1, *event[5:9]))
            if checked:
                counts = verified.setdefault((day, app, model, sid, pid), [0, 0])
                counts[0] += event[9]
                counts[1] += event[10]
    for group, key, nums in gcp:
        add('remote', *group, False, meta.lookup('gcp', '', key), nums)

    output = []
    for index, original in enumerate(rows):
        row = [*original[:9], original[9] if len(original)>9 else 'local', False]
        day, app, model, sid = row[:4]
        origin = ('remote' if row[9] != 'local' else 'archive' if not sid else
                  'tail' if index >= tail_start else 'cc')
        found = parts.get((origin, day, app, model, sid, False))
        if found:
            partial = origin == 'archive'
            chunks = split(row, found, residual=partial)
        else:
            pid = meta.lookup(app, sid) if origin in ('cc', 'tail') else ''
            chunks = [[*row, pid]]
        if origin == 'tail' and verified:
            for chunk in chunks:
                counts = verified.get((day, app, model, sid, chunk[11]))
                if counts and counts[0] <= chunk[7] and counts[1] <= chunk[8]:
                    # Optional trailing fields keep all original column positions stable.
                    chunk.extend(counts)
        output.extend(chunks)
    return output, meta.display(output)
