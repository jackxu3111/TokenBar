import collect as c
import os
import projects as p
import shutil
import subprocess
import sys
from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from contextlib import closing, redirect_stdout
from io import StringIO


class StatusTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / 'Library/Application Support/TokenBar/status.json'
        self.sample = dict(version=1, date='2026-06-01', timezone='Asia/Shanghai',
                           today_tokens=1500, today_cost_usd=0.15, week_tokens=2500, week_cost_usd=0.35,
                           updated_at='2026-06-01T15:59:59Z')

    def test_status_cli_only_needs_the_cache(self):
        # Copy the entry point alone so any attempted collector import also fails.
        script = self.root / 'collect.py'
        shutil.copy(c.__file__, script)
        env = dict(os.environ, HOME=str(self.root), LOCALAPPDATA=str(self.path.parents[1]))
        def run(*args):
            return subprocess.run([sys.executable, '-IB', str(script), *args], env=env, cwd=self.root,
                                  capture_output=True, text=True, timeout=5)

        missing = run('--status', '--json')
        self.assertEqual(missing.returncode, 0, missing.stderr)
        self.assertEqual(json.loads(missing.stdout), {'state': 'uninitialized', 'stale': True})
        self.assertFalse(self.path.parent.exists())
        self.path.parent.mkdir(parents=True)
        now = c.dt.datetime.now(c.dt.timezone.utc)
        data = dict(self.sample, date=now.date().isoformat(), timezone='UTC', updated_at=now.isoformat(),
                    session='private', endpoint='private', token='private')
        self.path.write_text(json.dumps(data))
        original = self.path.stat().st_mtime_ns
        result = json.loads(run('--status', '--json').stdout)
        self.assertEqual(set(result), set(self.sample) | {'state', 'stale'})
        self.assertEqual((result['state'], result['stale']), ('ok', False))
        self.assertNotIn('private', json.dumps(result))
        for args in [('--status',), ('--status', '--plain')]:
            self.assertEqual(run(*args).stdout, 'Today 1,500 $0.15 | Week 2,500 $0.35\n')
        for args in [('--json',), ('--status', '--plain', '--json'), ('--status', 'UTC')]:
            self.assertEqual(run(*args).returncode, 2)
        self.assertEqual(self.path.stat().st_mtime_ns, original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        old = now - c.dt.timedelta(days=1)
        self.path.write_text(json.dumps(dict(data, date=old.date().isoformat(), updated_at=old.isoformat())))
        self.assertEqual(run('--status').stdout, 'TokenBar stale\n')

    def test_status_midnight_expiration_and_validation(self):
        self.path.parent.mkdir(parents=True)
        def read(at, **changes):
            self.path.write_text(json.dumps(dict(self.sample, **changes)))
            return c.read_status(self.path, c.dt.datetime.fromisoformat(at + '+00:00'))

        before = '2026-06-01T15:59:59'
        self.assertFalse(read(before)['stale'])
        self.assertTrue(read('2026-06-01T16:00:00')['stale'])
        self.assertFalse(read('2026-06-01T16:00:00', timezone='UTC')['stale'])
        self.assertFalse(read(before, updated_at='2026-06-01T15:50:00Z')['stale'])
        self.assertTrue(read(before, updated_at='2026-06-01T15:49:59Z')['stale'])
        self.assertTrue(read(before, updated_at='2026-06-01T16:00:00Z')['stale'])
        self.assertFalse(read('2026-03-08T10:01:00', timezone='America/Los_Angeles',
                              date='2026-03-08', updated_at='2026-03-08T09:59:00Z')['stale'])
        for invalid in [dict(timezone='../private'), dict(timezone='Missing/Zone'), dict(version=2),
                        dict(updated_at=1), dict(updated_at=before), dict(week_cost_usd=float('inf')),
                        dict(week_tokens=1499), dict(week_cost_usd=0.14),
                        dict(today_tokens=True), dict(today_tokens=-1), dict(week_tokens=2**63)]:
            self.assertEqual(read(before, **invalid), {'state': 'unavailable', 'stale': True})
        for raw in [b'{', b'\xff', b' ' * 4097]:
            self.path.write_bytes(raw)
            self.assertEqual(c.read_status(self.path)['state'], 'unavailable')


@patch.dict(c.os.environ, TOKENBAR_AGY_DIR='')
class UsageTest(unittest.TestCase):
    def test_windows_optional_logs_zone_switch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c, 'warnings', set()):
            home = Path(tmp)
            extra = home / 'profiles'
            logs = extra / 'profile/brain/s1/.system_generated/logs'
            logs.mkdir(parents=True)
            record = dict(type='PLANNER_RESPONSE', created_at='2026-06-01T16:01:00Z',
                          step_index=1, model='demo', input_tokens=12, output_tokens=3)
            (logs / 'transcript_full.jsonl').write_text(json.dumps(record) + '\n')
            with patch.multiple(c, HOME=home, ROOT=home/'cache', CC=home/'cc.db', OC=home/'oc.db'), \
                    patch.object(c.sys, 'platform', 'win32'):
                self.assertEqual(list(c.files()), [])
                c.os.environ['TOKENBAR_AGY_DIR'] = str(extra)
                for zone, day in [('Asia/Shanghai', '2026-06-02'), ('UTC', '2026-06-01')]:
                    with redirect_stdout(StringIO()) as out:
                        c.main(c.ZoneInfo(zone))
                    snap = json.loads(out.getvalue())
                    self.assertEqual(len(snap['rows']), 1)
                    self.assertEqual(snap['prices'], {'*': [0.3, 1.2, 0.006, 0]})
                    self.assertEqual(snap['aliases'], {})
                    self.assertEqual(snap['rows'][0][:3], [day, 'agy', 'demo'])
                    self.assertEqual(snap['rows'][0][4:9], [1, 12, 3, 0, 0])
                    self.assertRegex(snap['clock'], r'^\d{2}:\d{2}:\d{2}$')

    def test_sources_config_and_env_override(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c, 'warnings', set()):
            home = Path(tmp)
            root = home / 'cache'
            root.mkdir()
            extra = home / 'profiles'
            logs = extra / 'profile/brain/s1/.system_generated/logs'
            logs.mkdir(parents=True)
            (logs / 'transcript_full.jsonl').write_text(
                json.dumps(dict(type='PLANNER_RESPONSE', created_at='2026-06-01T16:01:00Z',
                                step_index=1, model='demo', input_tokens=5, output_tokens=2)) + '\n')
            (root / 'sources.json').write_text(json.dumps({'agy_dir': str(extra)}), encoding='utf-8')
            with patch.multiple(c, HOME=home, ROOT=root, CC=home/'cc.db', OC=home/'oc.db'), \
                    patch.dict(c.os.environ, {}, clear=False):
                c.os.environ.pop('TOKENBAR_AGY_DIR', None)
                self.assertEqual(c.resolve_agy_dir(), extra)
                self.assertEqual(len(list(c.files())), 1)
                c.os.environ['TOKENBAR_AGY_DIR'] = ''
                self.assertIsNone(c.resolve_agy_dir())
                self.assertEqual(list(c.files()), [])
                c.os.environ['TOKENBAR_AGY_DIR'] = 'relative/dir'
                self.assertIsNone(c.resolve_agy_dir())
                self.assertIn('Antigravity 额外目录需使用绝对路径', c.warnings)

    def test_cost_key(self):
        for name in ['provider/demo-free', 'Demo:free', 'demo@128k', 'DEMO']:
            self.assertEqual(c.normalize(name),'demo')
        self.assertEqual(c.normalize('demo-1214'), 'demo-1214')
        self.assertEqual(c.normalize(None), 'unknown')

    def test_standard_logs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c, 'HOME', Path(tmp)):
            logs = c.HOME/'.gemini/antigravity/brain/session/.system_generated/logs/chunks/transcript_full'
            logs.mkdir(parents=True)
            chunk = logs/'1.jsonl'
            chunk.touch()
            self.assertEqual(list(c.files()), [('agy', chunk)])

    def test_splits(self):
        x = dict(type='token_usage_record',timestamp=100,payload=dict(thread_id='a',model='m',
                 usage=dict(input_tokens=100,cached_input_tokens=75,output_tokens=20,reasoning_output_tokens=8)))
        self.assertEqual(c.event('codex',x,None)[-4:],(25,20,75,0))
        x = dict(type='assistant',timestamp=100,message=dict(id='a',model='m',
                 usage=dict(input_tokens=100,cache_read_input_tokens=75,output_tokens=20)))
        self.assertEqual(c.event('claude',x,Path('chat.jsonl'))[-4:],(100,20,75,0))

    def test_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            oc = home/'opencode.db'
            with closing(sqlite3.connect(oc)) as db, db:
                db.execute('create table session_message(session_id,id,time_created,data,type)')
                msg = dict(model=dict(id='demo-free'),tokens=dict(input=12,output=3,reasoning=4,cache=dict(read=8,write=1)))
                db.execute("insert into session_message values('s','m',1700000000000,?,'assistant')",(json.dumps(msg),))
            with patch.multiple(c, HOME=home,ROOT=home/'cache',CC=home/'cc.db',OC=oc):
                for i in range(2):
                    with redirect_stdout(StringIO()) as out:
                        c.main()
                    rows = json.loads(out.getvalue())['rows']
                    self.assertEqual(len(rows),1)
                    self.assertEqual(rows[0][4:9],[1,12,7,8,1])
                c.CC.touch()
                with patch.object(c,'history',return_value=([r[:9] for r in rows],{'opencode':1700000000},{},[])):
                    with redirect_stdout(StringIO()) as out:
                        c.main()
                    self.assertEqual(json.loads(out.getvalue())['rows'],rows)
                c.CC.unlink()
                with redirect_stdout(StringIO()) as out:
                    c.main()
                self.assertEqual(json.loads(out.getvalue())['rows'],rows)

    def test_fresh_db_has_no_gcp(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c, 'warnings', set()):
            home = Path(tmp)
            with patch.multiple(c, HOME=home, ROOT=home/'cache', CC=home/'cc.db', OC=home/'oc.db'):
                with redirect_stdout(StringIO()) as out:
                    c.main(c.ZoneInfo('Asia/Shanghai'))
                snap = json.loads(out.getvalue())
                self.assertEqual(snap['sources'], [])
                self.assertEqual(snap['rows'], [])
                self.assertEqual(snap['warnings'], [])

    def test_legacy_gcp_migration(self):
        import remote
        with tempfile.TemporaryDirectory() as tmp, patch.object(c, 'warnings', set()):
            db_path = Path(tmp) / 'usage.sqlite'
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute('create table tail(id primary key,t,app,model,sid,i,o,r,w)')
                db.execute('create table gcp_cache(id integer primary key, signature text, data text)')
                db.execute('create table gcp_remote(id primary key,t,sid,model,i,o,r,w,app)')
                k1 = c.digest('claude:s1:m1')
                k2 = c.digest('agy:s2:step1')
                sid1 = c.digest('s1')
                sid2 = c.digest('s2')
                db.execute('insert into gcp_cache values(1,?,?)', ('sig', json.dumps({
                    k1: [1700000000, sid1, 'claude-sonnet-4-6', 10, 20, 30, 0]
                })))
                db.execute('insert into gcp_remote values(?,?,?,?,?,?,?,?,?)',
                           (k1, 1700000010, sid1, 'claude-sonnet-4-6', 15, 25, 30, 0, 'claude'))
                db.execute('insert into gcp_remote values(?,?,?,?,?,?,?,?,?)',
                           (k2, 1700000100, sid2, 'gemini-2.5-pro', 100, 50, 0, 0, 'agy'))
            with closing(sqlite3.connect(db_path)) as db:
                c.ensure_remote_schema(db)
                c.migrate_legacy_gcp(db)
                sources = c.list_remote_sources(db)
                self.assertEqual(len(sources), 1)
                self.assertEqual(sources[0]['id'], 'legacy-gcp')
                self.assertEqual(sources[0]['name'], 'GCP 历史')
                self.assertEqual(sources[0]['kind'], 'snapshot')
                self.assertEqual(sources[0]['records'], 2)
                rows = c.remote_rows(db, [], c.ZoneInfo('UTC'))
                self.assertEqual(len(rows), 2)
                self.assertTrue(all(r[9] == 'legacy-gcp' for r in rows))
                # Newer remote row wins over older cache row.
                claude_row = [r for r in rows if r[1] == 'claude'][0]
                self.assertEqual(claude_row[4:9], [1, 15, 25, 30, 0])
                # Legacy tables are preserved for rollback safety.
                tables = {n for n, in db.execute("select name from sqlite_master where type='table'")}
                self.assertIn('gcp_cache', tables)
                self.assertIn('gcp_remote', tables)
                # Rename and delete must NOT re-migrate.
                remote.update_source(db, 'legacy-gcp', {'name': '旧云主机归档'})
                self.assertEqual(c.list_remote_sources(db)[0]['name'], '旧云主机归档')
                remote.delete_source(db, 'legacy-gcp')
                c.migrate_legacy_gcp(db)
                self.assertEqual(c.list_remote_sources(db), [])

    def test_remote_agent_all_agents(self):
        import remote_agent
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            # Claude (streaming dedup + synthetic ignored + prompt excluded)
            cf = home / '.claude/projects/secret-project/chat.jsonl'
            cf.parent.mkdir(parents=True)
            cf.write_text('\n'.join([
                json.dumps(dict(type='user', timestamp='2026-10-01T10:00:00Z', message=dict(content='TOP_SECRET_PROMPT'))),
                json.dumps(dict(type='assistant', timestamp='2026-10-01T10:00:01Z', sessionId='s1',
                                message=dict(id='m1', model='claude-sonnet-4-6', content='SECRET_REPLY',
                                             usage=dict(input_tokens=10, output_tokens=5)))),
                json.dumps(dict(type='assistant', timestamp='2026-10-01T10:00:02Z', sessionId='s1',
                                message=dict(id='m1', model='claude-sonnet-4-6',
                                             usage=dict(input_tokens=10, output_tokens=20, cache_read_input_tokens=5)))),
                json.dumps(dict(type='assistant', timestamp='2026-10-01T10:00:03Z', sessionId='s1',
                                message=dict(id='m2', model='<synthetic>', usage=dict(input_tokens=99, output_tokens=99)))),
            ]) + '\n')
            # Codex
            xf = home / '.codex/sessions/2026/10/01/rollout.jsonl'
            xf.parent.mkdir(parents=True)
            xf.write_text(json.dumps(dict(
                type='token_usage_record', timestamp='2026-10-01T10:01:00Z',
                payload=dict(thread_id='t1', response_id='r1', model='gpt-5.6-luna',
                             usage=dict(input_tokens=100, cached_input_tokens=60, output_tokens=15))
            )) + '\n')
            # Antigravity (full transcript preferred over chunk)
            agy_log = home / '.gemini/antigravity/brain/b1/.system_generated/logs'
            (agy_log / 'chunks/transcript_full').mkdir(parents=True)
            (agy_log / 'transcript_full.jsonl').write_text(json.dumps(dict(
                type='PLANNER_RESPONSE', created_at='2026-10-01T10:02:00Z',
                step_index=1, model='gemini-3.8-flash', input_tokens=30, output_tokens=10, cache_read_tokens=5
            )) + '\n')
            (agy_log / 'chunks/transcript_full/c1.jsonl').write_text(json.dumps(dict(
                type='PLANNER_RESPONSE', created_at='2026-10-01T10:02:00Z',
                step_index=2, model='gemini-3.8-flash', input_tokens=999, output_tokens=999
            )) + '\n')
            # OpenCode
            oc = home / '.local/share/opencode/opencode.db'
            oc.parent.mkdir(parents=True)
            with closing(sqlite3.connect(oc)) as db, db:
                db.execute('create table session_message(session_id,id,time_created,data,type)')
                msg = dict(model=dict(id='deepseek-v4.1-flash-free'),
                           tokens=dict(input=12, output=3, reasoning=4, cache=dict(read=8, write=1)))
                db.execute("insert into session_message values('os1','om1',1760000000000,?,'assistant')", (json.dumps(msg),))
            # Gemini CLI
            gf = home / '.gemini/tmp/proj/chats/session-g1.jsonl'
            gf.parent.mkdir(parents=True)
            gf.write_text(json.dumps(dict(
                id='g1', timestamp='2026-10-01T10:03:00Z', model='gemini-2.5-pro',
                tokens=dict(input=50, cached=20, output=10, thoughts=5)
            )) + '\n')
            # Copilot
            cp = home / '.copilot/session-state/cs1/events.jsonl'
            cp.parent.mkdir(parents=True)
            cp.write_text(json.dumps(dict(
                id='c1', type='session.usage_record', timestamp='2026-10-01T10:04:00Z',
                data=dict(usage=dict(model='gpt-5.6-luna', inputTokens=40, outputTokens=8,
                                     cacheReadTokens=10, cacheWriteTokens=0,
                                     accounting=dict(sourceSessionId='cs1')))
            )) + '\n')
            # Grok Build
            gr = home / '.grok/sessions/s/1/usage.json'
            gr.parent.mkdir(parents=True)
            gr.write_text(json.dumps(dict(
                sessionId='gs1',
                turns=[dict(turnNumber=1, endedAt='2026-10-01T10:05:00Z',
                            modelUsage={'grok-4': dict(inputTokens=30, outputTokens=6, cachedReadTokens=10)})]
            )))
            payload = remote_agent.export(home)
            raw_json = json.dumps(payload)
            self.assertEqual(payload['schema'], 'tokenbar.remote.v1')
            self.assertNotIn('TOP_SECRET_PROMPT', raw_json)
            self.assertNotIn('SECRET_REPLY', raw_json)
            self.assertNotIn('secret-project', raw_json)
            apps = {v[7] for v in payload['events'].values()}
            self.assertEqual(apps, {'claude', 'codex', 'agy', 'opencode', 'gemini', 'copilot', 'grokbuild'})
            self.assertEqual(len(payload['events']), 7)
            claude_evt = [v for v in payload['events'].values() if v[7] == 'claude'][0]
            self.assertEqual(claude_evt[3:7], [10, 20, 5, 0])

    def test_remote_agent_http_server_and_sync(self):
        import remote
        import remote_agent
        import threading
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            srv_home = root / 'server_home'
            cf = srv_home / '.claude/projects/demo/chat.jsonl'
            cf.parent.mkdir(parents=True)
            cf.write_text(json.dumps(dict(
                type='assistant', timestamp='2026-10-01T10:00:00Z', sessionId='s1',
                message=dict(id='m1', model='claude-sonnet-4-6',
                             usage=dict(input_tokens=100, output_tokens=20, cache_read_input_tokens=50))
            )) + '\n')
            server = remote_agent.make_server(srv_home, host='127.0.0.1', port=0, token='secret-tok')
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f'http://127.0.0.1:{port}/v1/usage'
                with self.assertRaises(HTTPError) as err:
                    urlopen(url, timeout=5)
                self.assertEqual(err.exception.code, 401)
                with self.assertRaises(HTTPError) as err2:
                    urlopen(Request(url, headers={'Authorization': 'Bearer wrong'}), timeout=5)
                self.assertEqual(err2.exception.code, 401)
                db_path = root / 'usage.sqlite'
                with patch.dict(os.environ, {'TOKENBAR_SECRET_BACKEND': 'file'}):
                    db = remote.open_db(db_path)
                    try:
                        added = remote.add_source(db, {'name': '阿里云测试机', 'kind': 'http', 'url': url, 'token': 'secret-tok'})
                        sid = added['id']
                        self.assertTrue(added['has_token'])
                        self.assertNotIn('secret-tok', json.dumps(added))
                        raw_cfg = db.execute('select config from remote_sources where id=?', (sid,)).fetchone()[0]
                        self.assertNotIn('secret-tok', raw_cfg)
                        tested = remote.test_source(db, {'kind': 'http', 'url': url, 'source_id': sid, 'keep_token': True})
                        self.assertTrue(tested['ok'])
                        self.assertEqual(tested['records'], 1)
                        synced = remote.sync_sources(db, source_id=sid)
                        self.assertEqual(synced['synced'], [sid])
                        self.assertEqual(synced['errors'], {})
                        self.assertEqual(synced['sources'][0]['records'], 1)
                        # Updating name keeps token intact.
                        upd = remote.update_source(db, sid, {'name': '公司 GPU 节点', 'keep_token': True})
                        self.assertEqual(upd['name'], '公司 GPU 节点')
                        self.assertTrue(upd['has_token'])
                        # Delete removes source, events, and secret.
                        remote.delete_source(db, sid)
                        self.assertEqual(c.list_remote_sources(db), [])
                        self.assertIsNone(remote._secret_store(db).get(sid, remote.normalize_http_origin(url)))
                    finally:
                        db.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_remote_object_list_and_snapshot_import(self):
        import remote
        with tempfile.TemporaryDirectory() as tmp:
            db = remote.open_db(Path(tmp) / 'usage.sqlite')
            try:
                compact = {'events': {c.digest('claude:a:1'): [1700000000, c.digest('a'), 'foo', 2, 3, 4, 5, 'claude']}}
                friendly = {'events': [{
                    'id': 'raw-event-id-1',
                    'timestamp': '2026-10-01T12:00:00Z',
                    'session': 'my-raw-session',
                    'agent': 'codex',
                    'model': 'gpt-5.6-luna',
                    'input_tokens': 50,
                    'output_tokens': 10,
                    'cache_read_tokens': 20,
                    'cache_write_tokens': 0,
                }]}
                r1 = remote.import_snapshot(db, compact, name='旧快照')
                self.assertEqual(r1['imported'], 1)
                r2 = remote.import_snapshot(db, friendly, source_id=r1['source']['id'])
                self.assertEqual(r2['total'], 2)
                rows = c.remote_rows(db, [], c.ZoneInfo('UTC'))
                self.assertEqual(len(rows), 2)
                for row in rows:
                    self.assertRegex(row[3], r'^[0-9a-f]{16}$')
                    self.assertEqual(row[9], r1['source']['id'])
            finally:
                db.close()

    def test_remote_validation_and_ssh_builder(self):
        import remote
        with self.assertRaises(remote.RemoteError):
            remote.validate_http_config({'url': 'file:///etc/passwd'})
        with self.assertRaises(remote.RemoteError):
            remote.validate_ssh_config({'target': '-oProxyCommand=evil'})
        with self.assertRaises(remote.RemoteError):
            remote.validate_ssh_config({'target': 'dev@host', 'python': '-c'})
        with self.assertRaises(remote.RemoteError):
            remote.validate_ssh_config({'target': 'dev@host', 'identity': '-bad'})
        cmd = remote.build_ssh_command({'target': 'dev@gpu-box', 'port': 2222, 'python': 'python3', 'identity': '~/.ssh/id_test'})
        self.assertEqual(cmd[:7], ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'RequestTTY=no'])
        self.assertIn('-p', cmd)
        self.assertIn('2222', cmd)
        self.assertIn('--', cmd)
        self.assertEqual(cmd[-2:], ['dev@gpu-box', 'python3 -I -B -'])
        self.assertIn('认证失败', remote._friendly_ssh_error('Permission denied (publickey).', 255))
        self.assertNotIn('secret-leak', remote._friendly_ssh_error('fatal: secret-leak path', 1))
        for bad_py in ('python3:evil', r'C:\Python\python.exe', '../bin/python3', '/usr/bin/../python3'):
            with self.assertRaises(remote.RemoteError):
                remote.validate_ssh_config({'target': 'dev@host', 'python': bad_py})
        for bad_port in (0, 65536, -1, 22.5, '22.5', 'abc', True):
            with self.assertRaises(remote.RemoteError):
                remote.validate_ssh_config({'target': 'dev@host', 'port': bad_port})
        self.assertEqual(remote.validate_ssh_config({'target': 'dev@host', 'port': ''})['port'], 0)
        self.assertNotIn('-p', remote.build_ssh_command({'target': 'dev@host', 'port': 0, 'python': 'python3'}))
        fake_payload = json.dumps({'schema': 'tokenbar.remote.v1', 'events': {
            c.digest('claude:s:1'): [1700000000, c.digest('s'), 'claude-sonnet-4-6', 5, 6, 7, 0, 'claude']
        }}).encode('utf-8')
        import io
        class _FakeProc:
            def __init__(self, out_bytes, rc=0):
                self.stdin = io.BytesIO()
                self.stdout = io.BytesIO(out_bytes)
                self.stderr = io.BytesIO(b'')
                self.returncode = rc
                self.killed = False
            def wait(self, timeout=None):
                return self.returncode
            def kill(self):
                self.killed = True
        fake_proc = _FakeProc(fake_payload)
        with patch.object(remote.subprocess, 'Popen', return_value=fake_proc):
            data = remote.fetch_ssh({'target': 'dev@gpu-box', 'port': 22, 'python': 'python3'})
            self.assertEqual(len(data['events']), 1)
        huge_proc = _FakeProc(b'x' * 2048)
        with patch.object(remote, 'MAX_SSH_STDOUT_BYTES', 512), \
             patch.object(remote.subprocess, 'Popen', return_value=huge_proc):
            with self.assertRaises(remote.RemoteError):
                remote.fetch_ssh({'target': 'dev@gpu-box', 'port': 22, 'python': 'python3'})
            self.assertTrue(huge_proc.killed)

    def test_remote_batch_a_security_and_privacy(self):
        import gzip
        import remote
        import remote_agent
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        # AUD-01: Reject all HTTP redirects and never leak Authorization header.
        seen_auth = []
        class _TargetHandler(BaseHTTPRequestHandler):
            def log_message(self, *args): return
            def do_GET(self):
                seen_auth.append(self.headers.get('Authorization'))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"events":{}}')

        target_srv = ThreadingHTTPServer(('127.0.0.1', 0), _TargetHandler)
        target_port = target_srv.server_address[1]
        class _RedirHandler(BaseHTTPRequestHandler):
            def log_message(self, *args): return
            def do_GET(self):
                loc = (f'http://127.0.0.1:{target_port}/target'
                       if self.path == '/cross' else self.path + '-next')
                self.send_response(302)
                self.send_header('Location', loc)
                self.end_headers()
        redir_srv = ThreadingHTTPServer(('127.0.0.1', 0), _RedirHandler)
        redir_port = redir_srv.server_address[1]

        # AUD-02: Gzip bomb & truncated gzip rejected.
        bomb = gzip.compress(b'A' * (2 * 1024 * 1024))
        class _GzipHandler(BaseHTTPRequestHandler):
            def log_message(self, *args): return
            def do_GET(self):
                body = bomb if self.path == '/bomb' else bomb[:40]
                self.send_response(200)
                self.send_header('Content-Encoding', 'gzip')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        gzip_srv = ThreadingHTTPServer(('127.0.0.1', 0), _GzipHandler)
        gzip_port = gzip_srv.server_address[1]

        # AUD-05 & AUD-07: Non-loopback requires token; non-ASCII Authorization gets 401.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                remote_agent.make_server(root, host='0.0.0.0', port=0, token='')
            with self.assertRaises(ValueError):
                remote_agent.make_server(root, host='0.0.0.0', port=0, token='   ')
            srv_allow = remote_agent.make_server(root, host='127.0.0.1', port=0, token='', allow_unauthenticated=True)
            srv_allow.server_close()
            with self.assertRaises(ValueError):
                remote_agent.make_server(root, host='127.0.0.1', port=0, token='中文令牌')
            auth_srv = remote_agent.make_server(root, host='127.0.0.1', port=0, token='ascii-tok')
            auth_port = auth_srv.server_address[1]

            threads = [
                threading.Thread(target=s.serve_forever, daemon=True)
                for s in (target_srv, redir_srv, gzip_srv, auth_srv)
            ]
            for th in threads:
                th.start()
            try:
                with self.assertRaises(remote.RemoteError):
                    remote.fetch_http({'url': f'http://127.0.0.1:{redir_port}/cross'}, token='secret')
                with self.assertRaises(remote.RemoteError):
                    remote.fetch_http({'url': f'http://127.0.0.1:{redir_port}/same'}, token='secret')
                self.assertEqual(seen_auth, [])

                # Transport policy: public HTTP+token rejected; private/Tailscale requires opt-in.
                with self.assertRaises(remote.RemoteError):
                    remote.validate_http_config({'url': 'http://example.com/v1/usage', 'token': 'tok'})
                with self.assertRaises(remote.RemoteError):
                    remote.validate_http_config({'url': 'http://100.64.1.2:8765/v1/usage', 'token': 'tok'})
                cfg_priv = remote.validate_http_config({
                    'url': 'http://100.64.1.2:8765/v1/usage', 'token': 'tok', 'allow_insecure_http': True
                })
                self.assertTrue(cfg_priv['allow_insecure_http'])
                # Userinfo rejected.
                with self.assertRaises(remote.RemoteError):
                    remote.validate_http_config({'url': 'https://user:pass@example.com/v1/usage'})
                # Non-ASCII token rejected on client config.
                with self.assertRaises(remote.RemoteError):
                    remote.validate_http_config({'url': 'https://example.com/v1/usage', 'token': '中文'})

                # Non-ASCII Authorization header yields 401 without crashing server.
                import http.client
                conn = http.client.HTTPConnection('127.0.0.1', auth_port, timeout=5)
                try:
                    conn.putrequest('GET', '/v1/health')
                    conn.putheader('Authorization', 'Bearer \xe4\xb8\xad\xe6\x96\x87'.encode('latin-1'))
                    conn.endheaders()
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 401)
                    resp.read()
                finally:
                    conn.close()

                # Gzip bomb & truncated gzip.
                with patch.object(remote, 'MAX_DECOMPRESSED_BYTES', 256 * 1024):
                    with self.assertRaises(remote.RemoteError):
                        remote.fetch_http({'url': f'http://127.0.0.1:{gzip_port}/bomb'})
                with self.assertRaises(remote.RemoteError):
                    remote.fetch_http({'url': f'http://127.0.0.1:{gzip_port}/trunc'})

                # AUD-08 & CDX-01 & CDX-12: migration, origin binding, detail redaction.
                with patch.dict(os.environ, {'TOKENBAR_SECRET_BACKEND': 'file'}):
                    db_path = root / 'legacy.sqlite'
                    raw_db = sqlite3.connect(db_path)
                    c.ensure_remote_schema(raw_db)
                    raw_db.execute(
                        "insert into remote_sources(id,name,kind,config,enabled,auto_sync,last_sync,last_error,created_at,sort_order)"
                        " values('s1','旧来源','http',?,1,1,0,'',1,0)",
                        (json.dumps({'url': f'http://127.0.0.1:{auth_port}/v1/usage?key=secretq', 'token': 'ascii-tok'}),),
                    )
                    raw_db.execute(
                        "insert into remote_sources(id,name,kind,config,enabled,auto_sync,last_sync,last_error,created_at,sort_order)"
                        " values('s2','SSH机','ssh',?,1,1,0,'',2,1)",
                        (json.dumps({'target': 'dev@host', 'port': 22, 'python': 'python3', 'identity': '/secret/id_ed25519'}),),
                    )
                    raw_db.commit()
                    raw_db.close()

                    db = remote.open_db(db_path)
                    try:
                        cfg_after = db.execute("select config from remote_sources where id='s1'").fetchone()[0]
                        self.assertNotIn('ascii-tok', cfg_after)
                        listed = {item['id']: item for item in c.list_remote_sources(db)}
                        self.assertTrue(listed['s1']['has_token'])
                        self.assertNotIn('secretq', listed['s1']['endpoint'])
                        self.assertEqual(listed['s2']['identity'], '')
                        self.assertIn('secretq', remote.get_source_detail(db, 's1')['endpoint'])
                        self.assertEqual(remote.get_source_detail(db, 's2')['identity'], '/secret/id_ed25519')
                        # Origin change blocks reusing saved token in both test & update.
                        with self.assertRaises(remote.RemoteError):
                            remote.test_source(db, {
                                'kind': 'http', 'source_id': 's1',
                                'url': f'http://127.0.0.1:{target_port}/v1/usage', 'keep_token': True,
                            })
                        with self.assertRaises(remote.RemoteError):
                            remote.update_source(db, 's1', {
                                'url': f'http://127.0.0.1:{target_port}/v1/usage', 'keep_token': True,
                            })
                    finally:
                        db.close()

                # AUD-10: snapshot & config size limits + non-regular file + event count limit.
                big_file = root / 'big.json'
                big_file.write_bytes(b'{}')
                with patch.object(remote, 'MAX_SNAPSHOT_BYTES', 1):
                    with self.assertRaises(remote.RemoteError):
                        remote._read_json_arg(str(big_file), max_bytes=1)
                with self.assertRaises(remote.RemoteError):
                    remote._read_json_arg(str(root), max_bytes=1024)
                with patch.object(remote, 'MAX_EVENTS', 1):
                    with self.assertRaises(remote.RemoteError):
                        remote.parse_events({'events': {'a': [1700000000, 's', 'm', 1, 1, 0, 0, 'claude'],
                                                        'b': [1700000001, 's', 'm', 1, 1, 0, 0, 'claude']}})

                # MacKeychainStore uses stdin -X hex (token never in argv).
                calls = []
                def _fake_sec(args, input=None, **kwargs):
                    calls.append((args, input))
                    out = 'my-tok\n' if 'find-generic-password' in args else ''
                    return type('R', (), {'returncode': 0, 'stdout': out, 'stderr': ''})()
                with patch.object(remote.subprocess, 'run', side_effect=_fake_sec):
                    ks = remote.MacKeychainStore(service='org.tokenbar.test')
                    ks.set('src1', 'https://example.com:443', 'my-tok')
                self.assertTrue(calls)
                self.assertNotIn('my-tok', ' '.join(calls[0][0]))
                self.assertIn('6d792d746f6b', calls[0][1])
            finally:
                for s in (target_srv, redir_srv, gzip_srv, auth_srv):
                    s.shutdown()
                    s.server_close()

    def test_batch_b_parity_migration_and_integrity(self):
        import remote
        import remote_agent
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home'
            # 1. AUD-04 + 补充点 A: local collect vs remote_agent parity on shared fixtures.
            # Codex 6-level deep path + >200B prefix before token_usage_record + duplicate no-response-id + legacy token_count.
            deep = home / '.codex/multica-sessions/a/b/c/d/e/rollout-00000000-0000-4000-8000-000000000001.jsonl'
            deep.parent.mkdir(parents=True)
            pad = 'x' * 240
            deep.write_text('\n'.join([
                json.dumps(dict(type='turn_context', payload=dict(turn_id='t1', model='gpt-5.4'))),
                json.dumps(dict(type='event_msg', timestamp='2026-10-01T09:59:00Z', payload=dict(
                    type='token_count',
                    info=dict(total_token_usage=dict(input_tokens=50, output_tokens=10, cached_input_tokens=20))
                ))),
                json.dumps(dict(padding=pad, type='token_usage_record', timestamp='2026-10-01T10:00:00Z', payload=dict(
                    thread_id='th1', turn_id='t1', model='gpt-5.4',
                    usage=dict(input_tokens=100, output_tokens=20, cached_input_tokens=10)
                ))),
                json.dumps(dict(padding=pad, type='token_usage_record', timestamp='2026-10-01T10:00:00Z', payload=dict(
                    thread_id='th1', turn_id='t1', model='gpt-5.4',
                    usage=dict(input_tokens=80, output_tokens=15, cached_input_tokens=5)
                ))),
            ]) + '\n', encoding='utf-8')
            # Claude assistant + synthetic + user
            cf = home / '.claude/projects/p/s1.jsonl'
            cf.parent.mkdir(parents=True)
            cf.write_text('\n'.join([
                json.dumps(dict(type='user', timestamp='2026-10-01T10:01:00Z', sessionId='s1',
                                message=dict(id='u1', model='claude-sonnet-4-6', usage=dict(input_tokens=99, output_tokens=99)))),
                json.dumps(dict(type='assistant', timestamp='2026-10-01T10:01:01Z', sessionId='s1',
                                message=dict(id='syn1', model='<synthetic>', usage=dict(input_tokens=500, output_tokens=500)))),
                json.dumps(dict(type='assistant', timestamp='2026-10-01T10:01:02Z', sessionId='s1',
                                message=dict(id='m1', model='claude-sonnet-4-6', usage=dict(input_tokens=30, output_tokens=10)))),
            ]) + '\n', encoding='utf-8')
            # AGY full transcript preferred over chunk.
            agy_log = home / '.gemini/antigravity/brain/b1/.system_generated/logs'
            (agy_log / 'chunks/transcript_full').mkdir(parents=True)
            (agy_log / 'transcript_full.jsonl').write_text(json.dumps(dict(
                type='PLANNER_RESPONSE', created_at='2026-10-01T10:02:00Z',
                step_index=1, model='gemini-3-flash', input_tokens=40, output_tokens=5, cache_read_tokens=2
            )) + '\n', encoding='utf-8')
            (agy_log / 'chunks/transcript_full/c1.jsonl').write_text(json.dumps(dict(
                type='PLANNER_RESPONSE', created_at='2026-10-01T10:02:00Z',
                step_index=2, model='gemini-3-flash', input_tokens=999, output_tokens=999
            )) + '\n', encoding='utf-8')

            exported = remote_agent.export(home)
            self.assertTrue(exported['complete'])
            self.assertEqual(exported['warnings'], [])
            cache = root / 'cache'
            cache.mkdir()
            db_path = cache / 'usage.sqlite'
            # Pre-seed CDX-13 historical synthetic row in tail.
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute('create table tail(id primary key,t,app,model,sid,i,o,r,w)')
                db.execute("insert into tail values('old-syn',1700000000,'claude','<synthetic>','s',99,99,0,0)")
            with patch.multiple(c, HOME=home, ROOT=cache, CC=home / 'no-cc.db', OC=home / 'no-oc.db', warnings=set()):
                with redirect_stdout(StringIO()) as out:
                    c.main(c.ZoneInfo('UTC'), True)
            snap = json.loads(out.getvalue())
            local_totals = (
                sum(r[5] for r in snap['rows']),
                sum(r[6] for r in snap['rows']),
                sum(r[7] for r in snap['rows']),
                sum(r[8] for r in snap['rows']),
            )
            remote_totals = tuple(sum(v[idx] for v in exported['events'].values()) for idx in (3, 4, 5, 6))
            self.assertEqual(local_totals, remote_totals)
            self.assertEqual(len(exported['events']), 5)
            with closing(sqlite3.connect(db_path)) as db:
                self.assertIsNone(db.execute("select 1 from tail where id='old-syn'").fetchone())

            # 2. AUD-06: Legacy GCP migration isolates bad rows and retries on read failure.
            gcp_db_path = root / 'gcp.sqlite'
            with closing(sqlite3.connect(gcp_db_path)) as db, db:
                db.execute('create table gcp_cache(id integer primary key, signature text, data text)')
                db.execute('create table gcp_remote(id primary key,t,sid,model,i,o,r,w,app)')
                good1 = c.digest('claude:s1:g1')
                good2 = c.digest('claude:s1:g2')
                db.execute('insert into gcp_cache values(1,?,?)', ('sig', json.dumps({
                    good1: [1700000000, c.digest('s1'), 'claude-sonnet-4-6', 10, 5, 0, 0],
                    'short': [1, 2],
                    'badnum': [1700000000, 's', 'm', 'oops', 0, 0, 0],
                    'badts': [999999999999, 's', 'm', 1, 1, 0, 0],
                    good2: [1700000005, c.digest('s1'), 'claude-sonnet-4-6', 7, 3, 0, 0],
                })))
                c.ensure_remote_schema(db)
                wset = set()
                class _FailRemoteDB:
                    def __init__(self, inner):
                        self._inner = inner
                    def execute(self, sql, *args, **kwargs):
                        if 'from gcp_remote' in sql:
                            raise sqlite3.OperationalError('locked')
                        return self._inner.execute(sql, *args, **kwargs)
                    def executemany(self, *args, **kwargs):
                        return self._inner.executemany(*args, **kwargs)
                    def __enter__(self):
                        self._inner.__enter__()
                        return self
                    def __exit__(self, *args):
                        return self._inner.__exit__(*args)
                c.migrate_legacy_gcp(_FailRemoteDB(db), warnings_set=wset)
                self.assertIn('旧 GCP 快照迁移失败', wset)
                self.assertIn('旧 GCP 迁移跳过异常记录', wset)
                self.assertIsNone(db.execute("select value from meta where key='legacy_gcp_migrated'").fetchone())
                wset2 = set()
                c.migrate_legacy_gcp(db, warnings_set=wset2)
                self.assertEqual(db.execute("select value from meta where key='legacy_gcp_migrated'").fetchone(), ('1',))
                self.assertEqual(db.execute("select count(*) from remote_events where source_id='legacy-gcp'").fetchone()[0], 2)
                rows_gcp = c.remote_rows(db, [], c.ZoneInfo('UTC'))
                self.assertEqual(sum(r[5] for r in rows_gcp), 17)

            # 3. AUD-09, AUD-16, CDX-02, CDX-06, CDX-14, SSH port=0 update compat.
            with patch.dict(os.environ, {'TOKENBAR_SECRET_BACKEND': 'file'}):
                rdb = remote.open_db(root / 'remote.sqlite')
                try:
                    ssh_src = remote.add_source(rdb, {'name': 'SSH默认端口', 'kind': 'ssh', 'target': 'dev@host', 'port': ''})
                    self.assertEqual(ssh_src['port'], 0)
                    ssh_upd = remote.update_source(rdb, ssh_src['id'], {'name': 'SSH改名'})
                    self.assertEqual(ssh_upd['name'], 'SSH改名')

                    http_src = remote.add_source(rdb, {'name': 'HTTP源', 'kind': 'http', 'url': 'https://example.com/v1/usage'})
                    with self.assertRaises(remote.RemoteError):
                        remote.import_snapshot(rdb, {'events': []}, source_id=http_src['id'])
                    with self.assertRaises(remote.RemoteError):
                        remote.parse_events({'schema': 'tokenbar.remote.v99', 'events': {}})
                    with self.assertRaises(remote.RemoteError):
                        remote.parse_events({'events': [{'timestamp': 1700000000, 'agent': 'claude', 'model': 'm', 'input': 1}]})
                    with self.assertRaises(remote.RemoteError):
                        remote.parse_events({'events': [{'id': 'big', 'timestamp': 1700000000, 'agent': 'claude', 'model': 'm', 'input': 10 ** 12}]})

                    ev_a = {'id': 'e1', 'timestamp': 1700000000, 'agent': 'claude', 'model': 'm', 'input': 5}
                    ev_b = {'id': 'e2', 'timestamp': 1700000001, 'agent': 'claude', 'model': 'm', 'input': 6}
                    imp1 = remote.import_snapshot(rdb, {'events': [ev_a, ev_b]}, name='顺序A')
                    imp2 = remote.import_snapshot(rdb, {'events': [ev_b, ev_a]}, source_id=imp1['source']['id'])
                    self.assertEqual(imp2['total'], 2)
                    sids = [r[0] for r in rdb.execute('select sid from remote_events where source_id=?', (imp1['source']['id'],)).fetchall()]
                    self.assertEqual(sids, ['', ''])

                    # CDX-02: deleting source during fetch must not leave orphan events.
                    def _delete_during_fetch(*args, **kwargs):
                        remote.delete_source(rdb, http_src['id'])
                        return {'schema': 'tokenbar.remote.v1', 'events': {'k1': [1700000000, 's', 'm', 5, 1, 0, 0, 'claude']}}
                    with patch.object(remote, 'fetch_source', side_effect=_delete_during_fetch):
                        remote.sync_sources(rdb, source_id=http_src['id'])
                    self.assertEqual(rdb.execute('select count(*) from remote_events where source_id=?', (http_src['id'],)).fetchone()[0], 0)

                    # CDX-14: partial export warning preserves data but sets last_error and excludes from synced.
                    http2 = remote.add_source(rdb, {'name': 'HTTP2', 'kind': 'http', 'url': 'https://example.com/v1/usage'})
                    partial_payload = {
                        'schema': 'tokenbar.remote.v1',
                        'complete': False,
                        'warnings': ['opencode'],
                        'counts': {'opencode_invalid': 1},
                        'events': {'k2': [1700000000, 's', 'm', 4, 2, 0, 0, 'claude']},
                    }
                    with patch.object(remote, 'fetch_source', return_value=partial_payload):
                        res = remote.sync_sources(rdb, source_id=http2['id'])
                    self.assertEqual(res['synced'], [])
                    self.assertIn(http2['id'], res['errors'])
                    row_after = rdb.execute('select last_sync, last_error from remote_sources where id=?', (http2['id'],)).fetchone()
                    self.assertEqual(row_after[0], 0)
                    self.assertIn('opencode', row_after[1])
                    self.assertEqual(rdb.execute('select count(*) from remote_events where source_id=?', (http2['id'],)).fetchone()[0], 1)

                    # CDX-02: config update during fetch drops stale response.
                    def _update_during_fetch(*args, **kwargs):
                        remote.update_source(rdb, http2['id'], {'name': 'HTTP2改名'})
                        return {'schema': 'tokenbar.remote.v1', 'events': {'k3': [1700000000, 's', 'm', 9, 9, 0, 0, 'claude']}}
                    with patch.object(remote, 'fetch_source', side_effect=_update_during_fetch):
                        remote.sync_sources(rdb, source_id=http2['id'])
                    self.assertIsNone(rdb.execute("select 1 from remote_events where source_id=? and id=?", (http2['id'], c.digest('k3'))).fetchone())
                finally:
                    rdb.close()

    def test_remote_display_excludes_private_configuration_and_diagnostics(self):
        import remote
        with closing(sqlite3.connect(':memory:')) as db:
            c.ensure_remote_schema(db)
            url = 'https://example.test:8443/private-route?auth=private-query'
            config = dict(target='private-user@box', python='/private-bin/python3', identity='/private-key')
            db.executemany("insert into remote_sources(id,name,kind,config,last_error) values(?,?,?,?,?)", [
                ('a', 'A', 'http', json.dumps(dict(url=url)), 'old stderr /private-log'),
                ('b', 'B', 'ssh', json.dumps(config), c.PARTIAL_SYNC_PREFIX + 'private-diagnostic'),
            ])
            listed = c.list_remote_sources(db)
            self.assertNotIn('private-', json.dumps(listed))
            self.assertEqual([x['endpoint'] for x in listed], ['https://example.test:8443', 'box'])
            self.assertEqual([x['sync_status'] for x in listed], ['failed', 'partial'])
            self.assertEqual(remote.get_source_detail(db, 'a')['endpoint'], url)
            ssh = remote.get_source_detail(db, 'b')
            self.assertEqual((ssh['endpoint'], ssh['python'], ssh['identity']),
                             (config['target'], config['python'], config['identity']))
        for payload in [dict(schema='/private-version', events={}),
                        dict(events={'key': [1700000000, 's', 'm', 1, 2, 3, 4, '/private-agent']})]:
            with self.assertRaises(remote.RemoteError) as error:
                remote.parse_events(payload)
            self.assertNotIn('private-', str(error.exception))

    def test_remote_health_snapshot(self):
        import remote
        with tempfile.TemporaryDirectory() as tmp, closing(remote.open_db(Path(tmp) / 'health.sqlite')) as db:
            sid = remote.add_source(db, {'name': 'Server', 'kind': 'ssh', 'target': 'dev@host'})['id']
            shanghai = c.ZoneInfo('Asia/Shanghai')
            first = c.list_remote_sources(db, shanghai)[0]
            self.assertEqual((first['sync_status'], first['last_attempt'], first['last_sync_time']), ('never', 0, ''))

            before = int(c.dt.datetime(2026, 6, 1, 15, 59, tzinfo=c.dt.timezone.utc).timestamp())
            after = before + 60
            empty = {'schema': 'tokenbar.remote.v1', 'events': {}}
            with patch.object(remote, 'fetch_source', return_value=empty), patch.object(remote.time, 'time', return_value=before):
                ok = remote.sync_sources(db, source_id=sid)['sources'][0]
            self.assertEqual((ok['sync_status'], ok['last_sync'], ok['last_attempt']), ('success', before, before))

            partial = dict(empty, complete=False, events={'one': [after, 's', 'm', 10, 2, 3, 4, 'claude']})
            with patch.object(remote, 'fetch_source', return_value=partial), patch.object(remote.time, 'time', return_value=after):
                remote.sync_sources(db, source_id=sid)
            info = c.list_remote_sources(db, shanghai)[0]
            self.assertEqual((info['sync_status'], info['last_sync'], info['last_attempt']), ('partial', before, after))
            self.assertEqual((info['last_sync_time'], info['last_attempt_time']), ('06-01 23:59', '06-02 00:00'))
            self.assertEqual(c.remote_rows(db, [], shanghai)[0][0], '2026-06-02')
            self.assertEqual(c.list_remote_sources(db, c.ZoneInfo('UTC'))[0]['last_attempt_time'], '06-01 16:00')
            self.assertEqual(c.remote_rows(db, [], c.ZoneInfo('UTC'))[0][0], '2026-06-01')

            with patch.object(remote, 'fetch_source', side_effect=remote.RemoteError('SSH 连接超时')), \
                    patch.object(remote.time, 'time', return_value=after + 1):
                failed = remote.sync_sources(db, source_id=sid)['sources'][0]
            self.assertEqual((failed['sync_status'], failed['last_sync'], failed['last_attempt']), ('failed', before, after + 1))
            self.assertEqual(failed['records'], 1)
            with patch.object(remote, 'fetch_source', return_value=empty), patch.object(remote.time, 'time', return_value=after + 2):
                recovered = remote.sync_sources(db, source_id=sid)['sources'][0]
            self.assertEqual((recovered['sync_status'], recovered['last_sync'], recovered['last_error']), ('success', after + 2, ''))

    def test_batch_c_sync_state_machine(self):
        import remote
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'TOKENBAR_SECRET_BACKEND': 'file'}):
            db = remote.open_db(Path(tmp) / 'sync.sqlite')
            try:
                # CDX-03: failed attempt sets last_attempt and backs off due_only retries.
                s_fail = remote.add_source(db, {'name': '故障源', 'kind': 'http', 'url': 'https://example.com/a', 'auto_sync': True})
                with patch.object(remote, 'fetch_source', side_effect=remote.RemoteError('timeout')) as fetch_mock:
                    r1 = remote.sync_sources(db, due_only=True, min_interval=300)
                    self.assertEqual(r1['attempted'], 1)
                    self.assertEqual(r1['synced'], [])
                    self.assertIn(s_fail['id'], r1['errors'])
                    row = db.execute('select last_sync, last_attempt, last_error from remote_sources where id=?', (s_fail['id'],)).fetchone()
                    self.assertEqual(row[0], 0)
                    self.assertGreater(row[1], 0)
                    self.assertEqual(row[2], 'timeout')
                    r2 = remote.sync_sources(db, due_only=True, min_interval=300)
                    self.assertEqual(r2['attempted'], 0)
                    self.assertEqual(r2['skipped'], 1)
                    self.assertEqual(fetch_mock.call_count, 1)
                    # Manual single-source sync bypasses backoff.
                    r3 = remote.sync_sources(db, source_id=s_fail['id'])
                    self.assertEqual(r3['attempted'], 1)
                    self.assertEqual(fetch_mock.call_count, 2)

                # CDX-04: manual sync-all includes enabled auto_sync=False; skips disabled; disabled single-source rejected.
                s_manual = remote.add_source(db, {'name': '手动源', 'kind': 'http', 'url': 'https://example.com/b', 'auto_sync': False})
                s_off = remote.add_source(db, {'name': '停用源', 'kind': 'http', 'url': 'https://example.com/c', 'enabled': False})
                ok_payload = {'schema': 'tokenbar.remote.v1', 'events': {}}
                with patch.object(remote, 'fetch_source', return_value=ok_payload):
                    r_due = remote.sync_sources(db, due_only=True, min_interval=300)
                    self.assertEqual(r_due['attempted'], 0)
                    r_all = remote.sync_sources(db, due_only=False)
                    self.assertEqual(r_all['attempted'], 2)
                    self.assertEqual(set(r_all['synced']), {s_fail['id'], s_manual['id']})
                    self.assertEqual(r_all['skipped'], 1)
                with self.assertRaises(remote.RemoteError):
                    remote.sync_sources(db, source_id=s_off['id'])
                # No enabled online sources yields attempted == 0.
                remote.update_source(db, s_fail['id'], {'enabled': False})
                remote.update_source(db, s_manual['id'], {'enabled': False})
                r_none = remote.sync_sources(db, due_only=False)
                self.assertEqual(r_none['attempted'], 0)
                self.assertEqual(r_none['skipped'], 3)
            finally:
                db.close()

    def test_prices(self):
        prices = {'demo': [1,2,3,4], 'zero': [0]*4}
        rates, aliases = c.resolve_prices(['demo','zero','unknown','demo-unlisted'], prices)
        self.assertEqual(rates, {'demo': prices['demo']})
        self.assertEqual(aliases, {})

    def test_aliases(self):
        base=[1,2,3,4]
        prices={m:base for m in ('claude-opus-4-6','gpt-demo','gemini-demo')}
        names=['claude-opus-4.6-thinking','claude-opus-4-6-thinking','gpt-demo-2025-01-01',
               'auto-gemini-demo-tiered-high','gemini-demo-task','gpt-demo:high']
        rates,aliases=c.resolve_prices(names+['unknown','gpt-demo-unlisted'],prices)
        self.assertEqual(set(rates),set(names))
        for name in names:
            self.assertEqual(rates[name],prices[aliases[name]])
        prices[names[0]]=[2,4,6,8]
        rates,aliases=c.resolve_prices(names,prices)
        self.assertEqual(rates[names[0]],prices[names[0]])
        self.assertNotIn(names[0],aliases)

    def test_reporting_zones(self):
        rows = [[c.stamp(when),'claude','x','s',1,2,3,4,5] for when in (
            '2026-12-28T15:59:59Z','2026-12-28T16:00:00Z')]
        east = c.group_days(rows,c.ZoneInfo('Asia/Shanghai'))
        west = c.group_days(rows,c.ZoneInfo('America/Los_Angeles'))
        self.assertEqual([r[0] for r in east],['2026-12-28','2026-12-29'])
        self.assertEqual(west,[['2026-12-28','claude','x','s',2,4,6,8,10]])
        self.assertEqual(c.group_days(west,c.ZoneInfo('Asia/Shanghai')),west)
        for when,expected in [('2026-07-02T07:30:00Z','2026-07-02'),('2026-12-02T07:30:00Z','2026-12-01')]:
            rows[0][0] = c.stamp(when)
            self.assertEqual(c.group_days(rows[:1],c.ZoneInfo('America/Los_Angeles'))[0][0],expected)


class ProjectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'sensitive-user'
        self.home.mkdir()
        self.cache = self.home / 'cache'
        self.oc = self.home / 'opencode.db'
        self.cc = self.home / 'cc.db'
        self.ledger = self.cache / 'usage.sqlite'
        context = patch.multiple(c, HOME=self.home, ROOT=self.cache, OC=self.oc, CC=self.cc, warnings=set())
        context.start()
        self.addCleanup(context.stop)
        env = patch.dict(os.environ, HOME=str(self.home), APPDATA=str(self.home), LOCALAPPDATA=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.work = self.home / 'private-parent'
        self.work.mkdir()

    def write(self, path, value):
        path = self.home / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding='utf-8')
        return path

    def execute(self, path, sql, args=()):
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            return db.execute(sql, args).fetchall()

    def query(self, sql):
        return self.execute(self.ledger, sql)

    def run_collect(self, labels=True, zone='UTC'):
        c.warnings.clear()
        with redirect_stdout(StringIO()) as out:
            c.main(c.ZoneInfo(zone), labels)
        snap = json.loads(out.getvalue())
        self.assertNotIn('项目归属暂不可用', snap['warnings'])
        self.assertNotIn('项目元数据不可用', snap['warnings'])
        for row in snap['rows']:
            self.assertIn(len(row), (12, 14))
            if len(row) == 14:
                self.assertEqual(row[9], 'local')
                self.assertTrue(0 <= row[12] <= row[7] and 0 <= row[13] <= row[8])
            self.assertIsInstance(row[10], bool)
            if row[11]:
                self.assertRegex(row[11], '^[a-f0-9]{16}$')
                self.assertIn(row[11], snap['projects'])
        return snap

    def metadata(self, labels=True, warnings=None):
        self.cache.mkdir(exist_ok=True)
        with closing(sqlite3.connect(self.ledger)) as db, db:
            m = p.Metadata(db, self.home, self.oc, labels, set() if warnings is None else warnings)
            m.save(db, 1)
            return m

    def test_read_db_retries_closed_wal(self):
        path = self.home/'closed.db'
        self.assertEqual(self.execute(path, 'pragma journal_mode=wal'), [('wal',)])
        self.execute(path, 'create table projects as select 42 as id')
        self.assertEqual(self.execute(path, 'pragma wal_checkpoint(truncate)'), [(0,0,0)])
        # macOS may retain empty sidecars after the last connection closes.
        wal = Path(str(path) + '-wal')
        wal.unlink(missing_ok=True)
        Path(str(path)+'-shm').unlink(missing_ok=True)
        uri = path.as_uri() + '?mode=ro'
        connect = sqlite3.connect

        def open_db(url, **options):
            if url == uri:
                raise sqlite3.OperationalError('unable to open database file')
            return connect(url, **options)

        for empty in (False, True):
            with self.subTest(empty_wal=empty), patch.object(p.sqlite3, 'connect', side_effect=open_db) as calls:
                if empty:
                    wal.touch()
                self.assertEqual(p.read_db(path, lambda db: 'select id from projects'), [(42,)])
                self.assertEqual([call.args[0] for call in calls.call_args_list], [uri, uri+'&immutable=1'])

    def test_read_db_never_ignores_nonempty_wal(self):
        path = self.home/'active.db'
        Path(str(path)+'-wal').write_bytes(b'pending')
        failure = sqlite3.OperationalError('unable to open database file')
        with patch.object(p.sqlite3, 'connect', side_effect=failure) as calls:
            with self.assertRaises(sqlite3.OperationalError) as caught:
                p.read_db(path, 'select 1')
        self.assertIs(caught.exception, failure)
        self.assertEqual(calls.call_count, 1)
        self.assertEqual(calls.call_args.args[0], path.as_uri()+'?mode=ro')

    def test_read_db_propagates_retry_failure(self):
        errors = [sqlite3.OperationalError('unable to open database file'),
                  sqlite3.OperationalError('retry failed')]
        with patch.object(p.sqlite3, 'connect', side_effect=errors) as calls:
            with self.assertRaises(sqlite3.OperationalError) as caught:
                p.read_db(self.home/'closed.db', 'select 1')
        self.assertIs(caught.exception, errors[1])
        self.assertEqual(calls.call_count, 2)

    def test_agy_legacy_columns(self):
        for idx, relation in enumerate(('parent_conversation_id', 'spawner_conversation_id', '')):
            path = self.home/f'.gemini/antigravity{idx}/conversation_summaries.db'
            self.execute(path, 'create table conversation_summaries(conversation_id,workspace_uris'
                         + (',' + relation if relation else '') + ')')
            self.execute(path, 'insert into conversation_summaries(conversation_id,workspace_uris) values(?,?)',
                         (f'parent{idx}',json.dumps([(self.work/'one').as_uri()])))
            if relation:
                self.execute(path, f"insert into conversation_summaries values(?,'[]',?)",
                             (f'child{idx}',f'parent{idx}'))
        warnings = set()
        m = self.metadata(warnings=warnings)
        self.assertFalse(warnings)
        for sid in ('parent0','parent1','parent2','child0','child1'):
            self.assertEqual(m.names[m.lookup('agy',c.digest(sid))], 'one')

    def test_dangling_worktree_copilot(self):
        repo = self.work/'moved'
        self.write(self.work/'.git/config', '[remote "origin"]\nurl=https://github.com/outer/repo')
        self.write(repo/'.git', 'gitdir: ../missing/.git/worktrees/moved')
        self.write('.copilot/session-state/cop/workspace.yaml', f'git_root: {repo}')
        warnings = set()
        m = self.metadata(warnings=warnings)
        self.assertFalse(warnings)
        pid = m.lookup('copilot',c.digest('cop'))
        self.assertEqual(m.kinds[pid], 'dir')
        self.assertEqual(m.names[pid], 'moved')
        self.assertEqual(p.identity(str(repo),'git@github.com:owner/repo.git')[0], 'remote:github.com/owner/repo')
        self.write(repo/'.git','gitdir: ../linked')
        self.write(self.work/'linked/commondir','../missing/.git')
        self.assertTrue(p.identity(str(repo))[0].startswith('dir:'))
        self.write(repo/'.git',r'gitdir: \\host\share')
        with patch.object(p,'git_origin',side_effect=AssertionError):
            self.assertTrue(p.identity(str(repo))[0].startswith('dir:'))
            with self.assertRaises(ValueError):
                p.identity(r'\\host\share')

    def test_timeout_stops_scan_and_retries_same_file(self):
        first = self.chat('a',[('1',self.work/'first')])
        self.chat('b',[('2',self.work/'second')])
        for labels in (True, False):
            warnings = set()
            with patch.object(p.Metadata,'contribution',side_effect=TimeoutError) as read:
                m = self.metadata(labels, warnings)
            self.assertEqual(read.call_count,1)
            self.assertEqual(m.cursor,p.pid_for(m.secret,str(first)))
            self.assertEqual(self.query("select value from project_kv where key='label_cursor'"),[(m.cursor,)])
            self.assertEqual(warnings,{'项目元数据稍后重试'} if labels else set())
            self.assertFalse(self.query('select * from meta_scanned'))
        self.assertTrue(self.metadata().lookup('claude',c.digest('a')))

    def test_chat_and_codex_large_line_filter(self):
        a, b = str(self.work/'one'), str(self.work/'two')
        def compact(**args):
            return json.dumps(args,separators=(',',':'))
        large = 'x' * 1000000
        path = self.write('.claude/projects/demo/chat.jsonl', '\n'.join([
            compact(sessionId='s',cwd=a),
            compact(sessionId='s',cwd=a,content=large),
            compact(sessionId='s',cwd=a,content=large,message=dict(id='m1',usage={})),
            compact(sessionId='other',cwd=a),
            json.dumps(dict(sessionId='s',cwd=b,message=dict(id='m2',usage={}))),
            compact(sessionId='s',cwd=a,extra={'cwd':b}),
        ]))
        with patch.object(p.json,'loads',wraps=json.loads) as decode:
            list(p.chat_log(path,float('inf')))
            self.assertLess(decode.call_count,6)
        log = self.write('.codex/sessions/session.jsonl','\n'.join([
            compact(type='response_item',payload=large+'session_meta'),
            compact(type='session_meta',payload=dict(id='thread',cwd=a)),
            compact(type='turn_context',payload=dict(cwd=b))]))
        with patch.object(p.json,'loads',wraps=json.loads) as decode:
            self.assertEqual(len(list(p.codex_log(log,float('inf')))),2)
            self.assertEqual(decode.call_count,2)
        m = self.metadata()
        self.assertFalse(m.lookup('claude',c.digest('s')))
        self.assertTrue(m.lookup('claude',c.digest('other')))
        for mid,name in [('m1','one'),('m2','two')]:
            pid = m.lookup('claude',c.digest('s'),c.digest('claude:s:'+mid))
            self.assertEqual(m.names[pid],name)

    def test_hot_skip_and_private_label_priority(self):
        self.write('.copilot/session-state/cop/workspace.yaml', f'cwd: {self.work / "small"}')
        chat = self.chat('a',[('m',self.work/'large')])
        initial = self.metadata()
        warnings = set()
        with patch.object(p.Metadata,'contribution',side_effect=AssertionError):
            self.metadata(warnings=warnings)
        self.assertFalse(warnings)
        self.execute(self.ledger,"update project_kv set value=? where key='label_cursor'",
                     (p.pid_for(initial.secret,str(chat)),))
        with patch.object(p,'chat_log',side_effect=TimeoutError):
            private = self.metadata(False,warnings)
        self.assertEqual(private.names[private.lookup('copilot',c.digest('cop'))],'small')
        self.assertFalse(warnings)
        self.assertFalse(self.query('select * from project_labels'))

    def test_private_name_recovery_preserves_cached_messages(self):
        a, b = self.work/'one', self.work/'two'
        self.chat('s',[('m1',a),('m2',b),('m3',a)])
        original = self.metadata()
        evidence = self.query('select * from meta_scanned')
        warnings = set()
        reader = p.chat_log
        def limited_reader(path, deadline):
            for n, record in enumerate(reader(path,deadline)):
                if n >= 2:
                    self.fail('short name scan read past the last missing PID')
                yield record
        with patch.object(p,'chat_log',limited_reader):
            private = self.metadata(False,warnings)
        self.assertEqual(private.names,original.names)
        self.assertFalse(warnings)
        self.assertEqual(self.query('select * from meta_scanned'),evidence)
        self.assertEqual(private.messages,original.messages)
        self.assertTrue(private.lookup('claude',c.digest('s'),c.digest('claude:s:m3')))
        self.assertFalse(self.query('select * from project_labels'))
        self.chat('s',[('m1',a),('m2',b),('m3',a),('m4',b)])
        changed = self.metadata(False,warnings)
        self.assertTrue(changed.lookup('claude',c.digest('s'),c.digest('claude:s:m4')))
        self.assertFalse(self.query('select * from project_labels'))

    def chat(self, sid, pairs, app='.claude'):
        lines = [dict(type='assistant', timestamp=1700000000+n, sessionId=sid, cwd=str(cwd),
                      message=dict(id=mid, model='demo', usage=dict(input_tokens=n+1)),
                      content='private-conversation') for n,(mid,cwd) in enumerate(pairs)]
        return self.write(app + '/projects/demo/' + sid + '.jsonl', '\n'.join(map(json.dumps,lines)))

    def test_qoder_detects_each_edition_without_token_counts(self):
        for root in ('.qoder', '.qoder-cn'):
            with self.subTest(root=root):
                usage = dict(input_tokens=0, output_tokens=0, cache_read_input_tokens=0,
                             cache_creation_input_tokens=0, credits=0.79, billable=True)
                row = dict(type='assistant', timestamp='2026-12-29T12:00:56.222Z',
                           message=dict(id='reply', model='auto', usage=usage))
                path = self.write(root + '/projects/demo/s.jsonl', json.dumps(row))
                for _ in range(2):
                    snap = self.run_collect()
                    self.assertEqual(snap['detected'], ['qoder'])
                    self.assertEqual(snap['rows'], [])
                    self.assertNotIn('qoder', snap['warnings'])
                self.assertEqual(c._AGENT.export(self.home)['events'], {})
                path.unlink()

    def test_qoder_local_remote_dedup_and_project_split(self):
        first = dict(type='assistant', timestamp='2026-12-29T12:00:56.222Z', sessionId='session-private',
                     cwd=str(self.work/'First'), message=dict(id='reply-1', model='Demo', content='private-text',
                         usage=dict(input_tokens=12, output_tokens=4, cache_read_input_tokens=20,
                                    cache_creation_input_tokens=3, credits=0.1)))
        second = dict(first, cwd=str(self.work/'Second'), message=dict(
            model='Demo', usage=dict(request_id='req-2', input_tokens=9, output_tokens=2)))
        partial = dict(first, message=dict(id='reply-1', model='Demo'))
        self.write('.qoder/projects/demo/one.jsonl', '\n'.join(map(json.dumps, [
            partial, first, dict(first, type='user', message=dict(id='ignore', usage=dict(input_tokens=50)))])))
        self.write('.qoder-cn/projects/demo/two.jsonl', '\n'.join(map(json.dumps, [first, second, second])))
        expected = {'First': [1, 12, 4, 20, 3], 'Second': [1, 9, 2, 0, 0]}
        for _ in range(2):
            snap = self.run_collect()
            self.assertEqual(snap['detected'], ['qoder'])
            self.assertEqual(len(snap['rows']), 2)
            self.assertEqual({snap['projects'][r[11]]['name']: r[4:9] for r in snap['rows']}, expected)
            for row in snap['rows']:
                self.assertEqual(row[:4], ['2026-12-29', 'qoder', 'demo', c.digest('session-private')])
                self.assertEqual(len(row), 12)
        payload = c._AGENT.export(self.home)
        self.assertTrue(payload['complete'])
        self.assertEqual(payload['counts']['qoder_files'], 2)
        self.assertCountEqual([r[3:] for r in payload['events'].values()],
                              [[12, 4, 20, 3, 'qoder'], [9, 2, 0, 0, 'qoder']])
        for secret in ('private-text', 'session-private', 'req-2', str(self.work)):
            self.assertNotIn(secret, json.dumps([snap, payload]))

    def test_agent_catalog_and_quota_requires_local_use(self):
        import agent_catalog
        cli = self.write('.local/bin/devin', '#!/bin/sh\nexit 1')
        cli.chmod(0o755)
        now = int(c.time.time())
        series = {
            'local|copilot|default|AIC': {'points': [[now-7200, 33, now+60], [now-8000, 31, now+60]]},
            'local|cursor|default|plan': {'points': [[now-1, 40, None]]},
            'local|codex|private-account|weekly': {'points': [[now, 35, None]]},
            'local|codex|default|weekly': {'points': [[now-61, 41, now-1]]},
            'remote|copilot|default|Chat': {'points': [[now-1, 57, None]]},
            'local|copilot|default|private-window': {'points': [[now, 70, None]]},
            'local|minimax|default|weekly': {'points': [[now, 101, None], [], [now, True, None]]},
        }
        cache = self.write('Library/Application Support/orca/orca-usage-readings.json',
                           json.dumps(dict(version=1, series=series)))
        with patch.object(c.sys, 'platform', 'darwin'):
            snap = self.run_collect()
            self.assertEqual(len(snap['tools']), 47)
            self.assertTrue(next(x['found'] for x in snap['tools'] if x['name'] == 'Devin'))
            self.assertEqual(snap['rows'], [])
            self.assertEqual(snap['detected'], [])
            # Unconfigured agents with no local session records are not shown at all.
            self.assertEqual(snap['quotas'], [])
            self.assertEqual(snap['quotaGaps'], [])
            self.assertNotIn('private-', json.dumps(snap))
            self.assertNotIn('quotas', c._AGENT.export(self.home))

    def test_codex_quota_comes_from_session_logs_without_orca(self):
        now = int(c.time.time())
        when = c.dt.datetime.fromtimestamp(now - 120, c.dt.timezone.utc).isoformat().replace('+00:00', 'Z')
        lines = [
            dict(type='event_msg', timestamp=when, payload=dict(type='token_count', info=dict(
                total_token_usage=dict(input_tokens=10, output_tokens=1, cached_input_tokens=0)),
                rate_limits=dict(primary=dict(used_percent=76.0, window_minutes=300, resets_at=now+3600),
                                 secondary=dict(used_percent=31.0, window_minutes=10080, resets_at=now+86400)))),
        ]
        self.write('.codex/sessions/2026/12/29/rollout-test.jsonl',
                   '\n'.join(json.dumps(x) for x in lines) + '\n')
        snap = self.run_collect()
        self.assertEqual(snap['detected'], ['codex'])
        self.assertEqual([(q['name'], q['window'], q['used'], q['stale']) for q in snap['quotas']],
                         [('Codex', '会话', 76, False), ('Codex', '每周', 31, False)])

    def test_claude_quota_from_oauth_usage(self):
        import agent_catalog
        now = 1_800_000_000
        zone = c.ZoneInfo('UTC')
        self.write('.claude/.credentials.json', json.dumps(
            {'claudeAiOauth': {'accessToken': 'secret-token', 'expiresAt': now*1000}}))
        payload = {'five_hour': {'utilization': 12.0, 'resets_at': '2027-01-15T12:00:00Z'},
                   'seven_day': {'utilization': 43.2, 'resets_at': '2027-01-20T04:00:00Z'}}
        with patch.object(agent_catalog, '_http_json', return_value=payload) as http:
            got = agent_catalog.quota_snapshot(self.home, zone, now=now, active={'Claude Code'})
        self.assertEqual([(q['name'], q['window'], q['used']) for q in got],
                         [('Claude Code', '会话', 12), ('Claude Code', '每周', 43)])
        self.assertEqual(http.call_args.args[0], 'https://api.anthropic.com/api/oauth/usage')
        self.assertNotIn('secret-token', json.dumps(got))

    def test_quota_filters_out_agents_not_used_here(self):
        now = int(c.time.time())
        readings = json.dumps(dict(
            version=1, series={
                'local|copilot|default|AIC': {'points': [[now-60, 33, None]]},
                'local|codex|default|weekly': {'points': [[now-1, 41, None]]},
                'local|minimax|default|weekly': {'points': [[now-1, 22, None]]},
            }))
        self.write('.claude/.credentials.json', json.dumps({'claudeAiOauth': {'accessToken': 't'}}))
        self.write('.codex/sessions/2026/12/29/rollout-test.jsonl', json.dumps(dict(
            type='event_msg', timestamp=c.dt.datetime.fromtimestamp(now - 120, c.dt.timezone.utc).isoformat().replace('+00:00','Z'),
            payload=dict(type='token_count', info=dict(total_token_usage=dict(input_tokens=1, output_tokens=1, cached_input_tokens=0)),
                         rate_limits=dict(primary=dict(used_percent=76.0, window_minutes=300, resets_at=now+3600))))) + '\n')
        for platform, base in (('linux', self.home/'.config'),
                               ('darwin', self.home/'Library/Application Support'),
                               ('win32', Path(os.environ['APPDATA']))):
            with self.subTest(platform=platform), patch.object(sys, 'platform', platform):
                cache = self.write(base/'orca/orca-usage-readings.json', readings)
                try:
                    with patch('urllib.request.urlopen', side_effect=OSError):
                        snap = self.run_collect()
                finally:
                    cache.unlink()
                self.assertEqual([(q['name'], q['window']) for q in snap['quotas']],
                                 [('Codex', '会话'), ('Codex', '每周')])
                self.assertEqual(snap['quotaGaps'], [])
                self.assertNotIn('secret-token', json.dumps(snap))

    def test_quota_cache_ttl_and_failure_backoff(self):
        import agent_catalog
        now = 1_800_000_000
        zone_utc = c.ZoneInfo('UTC')
        zone_sh = c.ZoneInfo('Asia/Shanghai')
        cache_path = self.cache / 'quota_cache.json'
        self.write('.claude/.credentials.json', json.dumps(
            {'claudeAiOauth': {'accessToken': 'super-secret-oauth-token'}}))
        reset_at = now + 65
        reset_iso = c.dt.datetime.fromtimestamp(reset_at, c.dt.timezone.utc).isoformat().replace('+00:00', 'Z')
        payload = {'five_hour': {'utilization': 24.0, 'resets_at': reset_iso}}
        with patch.object(agent_catalog, '_http_json', return_value=payload) as http:
            first = agent_catalog.quota_snapshot(self.home, zone_utc, now=now, active={'Claude Code'}, cache_path=cache_path)
            self.assertEqual(http.call_count, 1)
            self.assertEqual([(q['name'], q['window'], q['used']) for q in first], [('Claude Code', '会话', 24)])
            raw_cache = cache_path.read_text(encoding='utf-8')
            self.assertNotIn('super-secret-oauth-token', raw_cache)
            # Second call within TTL uses cache with zero HTTP calls.
            cached = agent_catalog.quota_snapshot(self.home, zone_sh, now=now + 50, active={'Claude Code'}, cache_path=cache_path)
            self.assertEqual(http.call_count, 1)
            self.assertEqual([(q['name'], q['window'], q['used']) for q in cached], [('Claude Code', '会话', 24)])
            # At now + 120 (past reset_at = now + 65) early refresh fires and drops expired window.
            refreshed = agent_catalog.quota_snapshot(self.home, zone_sh, now=now + 120, active={'Claude Code'}, cache_path=cache_path)
            self.assertEqual(http.call_count, 2)
            self.assertEqual(refreshed, [])
        # Use a fresh cache with a future reset window to test TTL hit directly, then failure backoff.
        cache_path2 = self.cache / 'quota_cache_tz.json'
        future_iso = c.dt.datetime.fromtimestamp(now + 3600, c.dt.timezone.utc).isoformat().replace('+00:00', 'Z')
        payload2 = {'five_hour': {'utilization': 30.0, 'resets_at': future_iso}}
        with patch.object(agent_catalog, '_http_json', return_value=payload2) as http:
            agent_catalog.quota_snapshot(self.home, zone_utc, now=now + 130, active={'Claude Code'}, cache_path=cache_path2)
            self.assertEqual(http.call_count, 1)
            hit = agent_catalog.quota_snapshot(self.home, zone_sh, now=now + 250, active={'Claude Code'}, cache_path=cache_path2)
            self.assertEqual(http.call_count, 1)
            expected_sampled = c.dt.datetime.fromtimestamp(now + 130, zone_sh).strftime('%m-%d %H:%M')
            self.assertEqual(hit[0]['sampled'], expected_sampled)
        # Early refresh right after window reset (now + 70 past reset at now + 65).
        short_cache = self.cache / 'quota_cache_short.json'
        with patch.object(agent_catalog, '_http_json', return_value=payload) as http:
            agent_catalog.quota_snapshot(self.home, zone_utc, now=now, active={'Claude Code'}, cache_path=short_cache)
            self.assertEqual(http.call_count, 1)
            agent_catalog.quota_snapshot(self.home, zone_utc, now=now + 50, active={'Claude Code'}, cache_path=short_cache)
            self.assertEqual(http.call_count, 1)
            agent_catalog.quota_snapshot(self.home, zone_utc, now=now + 70, active={'Claude Code'}, cache_path=short_cache)
            self.assertEqual(http.call_count, 2)
        # HTTP failure after TTL keeps prior readings and backs off for 300s.
        with patch.object(agent_catalog, '_http_json', return_value=None) as http:
            failed = agent_catalog.quota_snapshot(self.home, zone_utc, now=now + 800, active={'Claude Code'}, cache_path=cache_path2)
            self.assertEqual(http.call_count, 1)
            self.assertEqual([(q['name'], q['used']) for q in failed], [('Claude Code', 30)])
            self.assertFalse(json.loads(cache_path2.read_text(encoding='utf-8'))['providers']['Claude Code']['ok'])
            backed_off = agent_catalog.quota_snapshot(self.home, zone_utc, now=now + 900, active={'Claude Code'}, cache_path=cache_path2)
            self.assertEqual(http.call_count, 1)
            self.assertEqual([(q['name'], q['used']) for q in backed_off], [('Claude Code', 30)])
            agent_catalog.quota_snapshot(self.home, zone_utc, now=now + 1101, active={'Claude Code'}, cache_path=cache_path2)
            self.assertEqual(http.call_count, 2)

    def test_claude_keychain_isolation_and_backoff(self):
        import agent_catalog
        import subprocess
        now = 1_800_000_000
        zone = c.ZoneInfo('UTC')
        cache_path = self.cache / 'quota_keychain.json'
        with patch.object(c.sys, 'platform', 'darwin'), patch.object(subprocess, 'run') as run:
            token, reason = agent_catalog._claude_token(self.home)
            self.assertIsNone(token)
            self.assertEqual(reason, 'no_creds')
            run.assert_not_called()
        with patch.object(agent_catalog, '_can_use_mac_keychain', return_value=True), \
             patch.object(subprocess, 'run', side_effect=subprocess.TimeoutExpired('security', 1.5)) as run:
            got = agent_catalog.quota_snapshot(self.home, zone, now=now, active={'Claude Code'}, cache_path=cache_path)
            self.assertEqual(got, [])
            self.assertEqual(run.call_count, 1)
            entry = json.loads(cache_path.read_text(encoding='utf-8'))['providers']['Claude Code']
            self.assertEqual(entry['keychain_blocked_until'], now + agent_catalog.QUOTA_KEYCHAIN_BACKOFF)
            # Past QUOTA_FAILURE_TTL (300s) but still inside keychain backoff: security CLI must not run.
            agent_catalog.quota_snapshot(self.home, zone, now=now + 600, active={'Claude Code'}, cache_path=cache_path)
            self.assertEqual(run.call_count, 1)
            # Credentials file arriving during backoff is used immediately without touching Keychain.
            self.write('.claude/.credentials.json', json.dumps({'claudeAiOauth': {'accessToken': 'file-tok'}}))
            payload = {'five_hour': {'utilization': 15.0, 'resets_at': '2027-01-15T12:00:00Z'}}
            with patch.object(agent_catalog, '_http_json', return_value=payload) as http:
                recovered = agent_catalog.quota_snapshot(self.home, zone, now=now + 601, active={'Claude Code'}, cache_path=cache_path)
            self.assertEqual([(q['name'], q['used']) for q in recovered], [('Claude Code', 15)])
            self.assertEqual(http.call_count, 1)
            self.assertEqual(run.call_count, 1)

    def test_codex_log_fallback_skips_when_api_succeeds_and_reads_tail(self):
        import agent_catalog
        now = 1_800_000_000
        zone = c.ZoneInfo('UTC')
        cache_path = self.cache / 'quota_codex.json'
        self.write('.codex/auth.json', json.dumps({'tokens': {'access_token': 'tok', 'account_id': 'acct'}}))
        api_payload = {'rate_limit': {'primary_window': {'used_percent': 22, 'reset_at': now + 3600}}}
        with patch.object(agent_catalog, '_http_json', return_value=api_payload), \
             patch.object(agent_catalog, '_codex_log_readings') as scan_logs:
            cold = agent_catalog.quota_snapshot(self.home, zone, now=now, active={'Codex'}, cache_path=cache_path)
            warm = agent_catalog.quota_snapshot(self.home, zone, now=now + 60, active={'Codex'}, cache_path=cache_path)
        self.assertEqual([(q['name'], q['used']) for q in cold], [('Codex', 22)])
        self.assertEqual([(q['name'], q['used']) for q in warm], [('Codex', 22)])
        scan_logs.assert_not_called()

        # Remove auth.json and verify large newer file is tail-scanned and older file is skipped.
        (self.home / '.codex/auth.json').unlink()
        when_new = c.dt.datetime.fromtimestamp(now - 60, c.dt.timezone.utc).isoformat().replace('+00:00', 'Z')
        when_old = c.dt.datetime.fromtimestamp(now - 1800, c.dt.timezone.utc).isoformat().replace('+00:00', 'Z')
        filler = (json.dumps({'type': 'note', 'text': 'x' * 200}) + '\n') * 1500
        tail_event = json.dumps({
            'type': 'event_msg', 'timestamp': when_new,
            'payload': {'rate_limits': {'primary': {'used_percent': 58.0, 'window_minutes': 300, 'resets_at': now + 3600}}}
        }) + '\n'
        old_event = json.dumps({
            'type': 'event_msg', 'timestamp': when_old,
            'payload': {'rate_limits': {'primary': {'used_percent': 11.0, 'window_minutes': 300, 'resets_at': now + 3600}}}
        }) + '\n'
        new_file = self.write('.codex/sessions/2026/12/30/new.jsonl', filler + tail_event)
        old_file = self.write('.codex/sessions/2026/12/30/old.jsonl', old_event)
        os.utime(new_file, (now, now))
        os.utime(old_file, (now - 1200, now - 1200))
        self.assertGreater(new_file.stat().st_size, agent_catalog.CODEX_LOG_TAIL_BYTES)
        orig_scan = agent_catalog._scan_codex_lines
        with patch.object(agent_catalog, '_scan_codex_lines', wraps=orig_scan) as wrapped_scan:
            fallback = agent_catalog.quota_snapshot(self.home, zone, now=now + 120, active={'Codex'})
        self.assertEqual([(q['name'], q['window'], q['used']) for q in fallback], [('Codex', '会话', 58)])
        self.assertEqual(wrapped_scan.call_count, 1)

    def test_pi_family_and_kimi_usage(self):
        for path in ('.pi/agent/sessions/demo/', '.omp/agent/sessions/demo/', '.openclaw/agents/main/sessions/'):
            header = dict(type='session', id='private-sid', cwd=str(self.work/'PiDemo'))
            reply = dict(type='message', id='step', timestamp=1700000000000, message=dict(
                role='assistant', model='Demo', usage=dict(input=9, output=5, cacheRead=6, cacheWrite=2)))
            self.write(path+'session.jsonl', '\n'.join(map(json.dumps, [header, reply, reply])))
        self.write('.kimi/sessions/w/s/wire.jsonl',json.dumps(dict(timestamp=1700000000.11,
            message=dict(type='StatusUpdate', payload=dict(message_id='step', token_usage=dict(
                input_other=7, output=3, input_cache_read=2, input_cache_creation=1))))))
        self.write('.kimi-code/sessions/w/s2/agents/main/wire.jsonl',json.dumps(dict(
            type='usage.record', time=1700000000000, usageScope='turn', model='kimi/demo',
            usage=dict(inputOther=3, output=2, inputCacheRead=5, inputCacheCreation=4))))
        snap = self.run_collect()
        self.assertEqual(len(snap['rows']), 5)
        self.assertCountEqual([r[4:9] for r in snap['rows'] if r[1]=='kimi'], [[1,7,3,2,1],[1,3,2,5,4]])
        for row in snap['rows']:
            if row[1] != 'kimi':
                self.assertEqual(row[4:9], [1,9,5,6,2])
                self.assertEqual(snap['projects'][row[11]]['name'], 'PiDemo')
        self.assertEqual(len(c._AGENT.export(self.home)['events']), 5)

    def test_muse_frames_and_vibe_cumulative(self):
        cwd = str(self.work/'Example')
        meta = dict(payload_type='runtime.session.metadata', payload=dict(record=dict(model_id='Muse',workspace_root=cwd)))
        event = dict(payload_type='runtime.session', recorded_at=1700000000000123, payload=dict(
            event=dict(kind='model_completed',usage=dict(input_tokens=90,cached_tokens=30,output_tokens=8,reasoning_tokens=5))))
        frame = dict(children=[dict(record_json=json.dumps(entry)) for entry in [meta,event]])
        self.write('.local/share/muse/sessions/2023/11/14/demo/session.jsonl',json.dumps(frame))
        self.write('.local/share/muse/sessions/2023/11/14/demo/subagent/child/session.jsonl',json.dumps(event))
        summary = dict(entry=dict(session=dict(id='s',updatedAt=1700000000000,
            tokenUsage=dict(inputTokens=10,outputTokens=7,cachedInputTokens=3)),
            metadata=dict(cwd=cwd,active_model='Vibe')))
        path = self.write('.vibe/logs/session/unified/s/listing-summary.json',json.dumps(summary))
        self.write('.vibe/logs/session/legacy/meta.json',json.dumps(dict(session_id='s2',start_time='2023-11-14T00:00:00Z',
            config=dict(active_model='Vibe2'),environment=dict(working_directory=cwd),
            stats=dict(session_prompt_tokens=15, session_completion_tokens=2, session_cached_tokens=4))))
        for n in (10, 25):
            summary['entry']['session']['tokenUsage']['inputTokens'] = n
            path.write_text(json.dumps(summary))
            snap = self.run_collect()
            self.assertEqual(len(snap['rows']), 3)
            self.assertCountEqual([r[4:9] for r in snap['rows']], [[1,60,8,30,0],[1,n-3,7,3,0],[1,11,2,4,0]])
            self.assertTrue(all(r[11] and r[0]=='2023-11-14' for r in snap['rows']))
            self.assertEqual(len(c._AGENT.export(self.home)['events']), 3)

    def test_zcode_minimax_databases(self):
        z = self.home/'.zcode/cli/db/db.sqlite'
        m = self.home/'.minimax/v2/sqlite/runtime-state.sqlite'
        self.execute(z, 'create table session(id,directory)')
        self.execute(z, 'insert into session values(?,?)', ('s', str(self.work/'Example')))
        self.execute(z, '''create table model_usage(session_id,id,completed_at,model_id,input_tokens,
            output_tokens,reasoning_tokens,cache_read_input_tokens,cache_creation_input_tokens,computed_total_tokens,status)''')
        self.execute(z, """insert into model_usage values ('s','a',1700000000000,'model',1,2,3,4,5,15,'completed'),
            ('s','b',1700000000000,'model',1,2,1,4,5,12,'completed'), ('s','c',1700000000000,'model',1,2,1,4,5,12,'error')""")
        self.execute(m, 'create table local_runtime_sessions(session_id,workspace_dir)')
        self.execute(m, 'insert into local_runtime_sessions values(?,?)', ('ss', str(self.work/'Example')))
        self.execute(m, '''create table local_runtime_token_usage(session_id,id,ts,model,input_tokens,output_tokens,
            reasoning_tokens,cache_read_tokens,cache_write_tokens)''')
        self.execute(m, "insert into local_runtime_token_usage values('ss',1,1700000000000,'mini',3,2,1,4,3)")
        for _ in range(2):
            snap = self.run_collect()
            self.assertEqual(snap['detected'], ['minimax-code', 'zcode'])
            self.assertEqual({r[1]:r[4:9] for r in snap['rows']}, {'zcode':[2,2,7,8,10], 'minimax-code':[1,3,3,4,3]})
            self.assertTrue(all(r[11] for r in snap['rows']))
        payload = c._AGENT.export(self.home)
        self.assertEqual(len(payload['events']), 3)
        self.assertNotIn('Example', json.dumps(payload))
        self.assertFalse(c._AGENT.export(self.home, since=1700000350)['events'])

    def test_cross_agent_git_and_privacy(self):
        repo = self.work / 'Repo'
        url = 'https://user:private-credential@github.com/Owner/Repo.git?secret#frag'
        self.write(repo/'.git/config', '[remote "origin"]\nurl = ' + url)
        (repo/'sub').mkdir()
        self.write(self.work/'clone/.git/config', '[remote "origin"]\nurl=git@GitHub.com:owner/repo.git')
        self.write(self.work/'wt/.git', 'gitdir: ../Repo/.git/worktrees/wt')
        self.write(repo/'.git/worktrees/wt/commondir', '../..')
        self.chat('a', [('a', repo/'sub'), ('b', self.work/'wt')])
        self.chat('b', [('c', self.work/'clone')], '.codebuddy')
        self.chat('c', [('d', self.work/'wt')], '.workbuddy-ai')
        result = self.run_collect()
        self.assertEqual(len(result['projects']), 1)
        pid = next(iter(result['projects']))
        self.assertEqual({r[11] for r in result['rows']}, {pid})
        self.assertEqual(result['projects'][pid]['kind'], 'git')
        self.assertEqual(self.run_collect()['projects'], result['projects'])
        self.assertTrue(self.query('select * from project_labels'))
        for _ in range(2):
            snap = self.run_collect(False)
            self.assertTrue(snap['projects'][pid]['name'])
            self.assertEqual(self.query('select * from project_labels'), [])
        self.assertEqual(self.query('select labels_enabled from project_meta_state'), [(0,)])
        snap = self.run_collect()
        self.assertTrue(self.query('select * from project_labels'))
        with closing(sqlite3.connect(self.ledger)) as db:
            data = self.ledger.read_bytes() + str(list(db.iterdump())).encode() + json.dumps(snap).encode()
        for needle in (str(self.home),'sensitive-user','private-parent','private-credential','private-conversation','github.com',url):
            self.assertNotIn(needle.encode(), data)

    def test_remote_paths_and_private_names(self):
        self.assertEqual(p.normalize_path('file:///C:/My%20App/x',self.home), 'C:/My App/x')
        self.assertEqual(p.normalize_path(r'\\?\C:\My App\x',self.home), 'C:/My App/x')
        self.assertEqual(p.normalize_path('/opt/a:b', self.home), '/opt/a:b')
        with patch.object(Path, 'stat', side_effect=AssertionError), patch.object(Path,'open',side_effect=AssertionError):
            for path in (r'\\host\dir', 'file://host/share', r'\\?\UNC\host\root', 'file:////host/share',
                         'file:///%5Chost/share', 'C:\\', '/', '/tmp/test', '/private/tmp/tmp',
                         '/private/var/folders/demo','C:/Users/me/AppData/Local/Temp/x', str(self.home),
                         str(self.home / '.codex/.tmp/x'), '/Users/a/orca/chat-scratch/b'):
                self.assertFalse(p.normalize_path(path,self.home), path)
        self.assertEqual(p.remote_id('ssh://a:b@Host:2244/Sub/Team/Case.git?token=123'), 'host:2244/Sub/Team/Case')
        self.assertNotEqual(p.remote_id('git@host:Case.git'),p.remote_id('git@host:case.git'))
        for name in ('sensitive-user','user:pass','C:\\x','other/name','ghp_foo','sk-foo','..'):
            self.assertFalse(p.clean_name(name, self.home))
        self.assertEqual(p.clean_name('A\u202eB\x00',self.home),'AB')
        self.assertEqual(len(p.clean_name('中'*100,self.home)),64)
        m = self.metadata()
        keys = ['0000aaaa11223344','0000aabb11223344','1111aabb11223344']
        self.assertEqual([v['code'] for v in m.display([[None]*11+[k] for k in keys]).values()],
                         ['0000aaaa','0000aabb','1111'])

    def test_ambiguous_origin_and_deleted_worktrees(self):
        repo = self.work / 'app'
        for extra in ('[includeIf "gitdir:path"]\npath=other','url=git@github.com:other/app.git',
                      '[url "x"]\ninsteadOf=https://'):
            self.write(repo/'.git/config','[remote "origin"]\nurl=git@github.com:owner/app.git\n'+extra)
            self.assertTrue(p.identity(str(repo))[0].startswith('common:'))
        state = self.home / '.codex/state_5.sqlite'
        self.execute(state,'create table threads(id,cwd,git_origin_url)')
        for sid in ['aaaa','bbbb']:
            self.execute(state,'insert into threads values(?,?,null)',(sid,str(self.home/'.codex/worktrees'/sid/'same')))
        self.write('.codex/archived_sessions/x.jsonl',json.dumps(
            dict(type='session_meta',payload=dict(id='old',cwd=str(repo)))))
        m = self.metadata()
        pids = {m.lookup('codex',c.digest(s)) for s in ('aaaa','bbbb','old')}
        self.assertNotIn('',pids)
        self.assertEqual(len(pids),3)

    def test_message_identity_and_conflict(self):
        a, b = self.work/'a', self.work/'b'
        self.chat('multi',[('first',a),('second',b),('conflict',a),('conflict',b)])
        snap = self.run_collect()
        names = {snap['projects'][r[11]]['name'] if r[11] else '':r[5] for r in snap['rows']}
        self.assertEqual(names,{'a':1,'b':2,'':4})
        self.assertFalse(self.metadata().lookup('claude',c.digest('multi')))

    def test_opencode_copilot_grok_gemini(self):
        a, b = self.work/'a', self.work/'b'
        self.execute(self.oc,'create table session_v2(id,project_id,directory)')
        self.execute(self.oc,'create table project(id,worktree,vcs)')
        self.execute(self.oc,"insert into project values('global',?,'git')",(str(b),))
        for sid, path in [('one',str(a)),('two',str(b)),('empty','')]:
            self.execute(self.oc,"insert into session_v2 values(?,'global',?)",(sid,path))
        self.write('.copilot/session-state/cop/workspace.yaml', f'git_root: "{a}"\ncwd: {b}')
        self.write('.grok/sessions/dir/gr/summary.json',json.dumps(dict(git_root_dir=str(a),git_remotes=['a','b'])))
        self.write('.grok/sessions/dir/two/prompt_context.json',json.dumps(dict(working_directory=str(a))))
        self.write('.gemini/tmp/slug/.project_root',str(a))
        self.write('.gemini/tmp/slug/chats/session-demo.jsonl','{"sessionId":"gem"}')
        m = self.metadata()
        pid = m.lookup('opencode',c.digest('one'))
        self.assertTrue(pid)
        self.assertNotEqual(pid,m.lookup('opencode',c.digest('two')))
        self.assertFalse(m.lookup('opencode',c.digest('empty')))
        for app,sid in [('copilot','cop'),('grokbuild','gr'),('grokbuild','two'),('gemini','session-demo'),('gemini','gem')]:
            self.assertEqual(m.lookup(app,c.digest(sid)),pid)

    def test_agy_union_parent_and_wal(self):
        a,b = (self.work/'a').as_uri(),(self.work/'b').as_uri()
        for idx in range(2):
            path = self.home/f'.gemini/antigravity{idx}/conversation_summaries.db'
            self.execute(path,'create table conversation_summaries(conversation_id,workspace_uris,parent_conversation_id,spawner_conversation_id)')
            for sid,ws,parent,spawner in [('a',[a,self.home.as_uri()],'',''),('b',[b],'',''),
                      ('dup',[[a],[b]][idx],'',''),('multi',[a,b],'',''),('child',[],'a','a'),
                      ('conflict',[],'a','b'),('loop',[],'loop','loop')]:
                self.execute(path,'insert into conversation_summaries values(?,?,?,?)',(sid,json.dumps(ws),parent,spawner))
        m = self.metadata()
        value = m.lookup('agy',c.digest('a'))
        self.assertTrue(value)
        self.assertEqual(value, m.lookup('agy',c.digest('child')))
        for sid in ('dup','multi','conflict','loop'):
            self.assertFalse(m.lookup('agy',c.digest(sid)))
        with closing(sqlite3.connect(path)) as writer:
            writer.execute('pragma journal_mode=wal')
            writer.execute('pragma wal_autocheckpoint=0')
            writer.execute("insert into conversation_summaries values('wal','[]','','')")
            writer.commit()
            self.metadata()
            old = path.stat().st_mtime_ns
            writer.execute("update conversation_summaries set workspace_uris=? where conversation_id='wal'",(json.dumps([a]),))
            writer.commit()
            self.assertEqual(old, path.stat().st_mtime_ns)
            self.assertEqual(self.metadata().lookup('agy',c.digest('wal')),value)


    def seed_cc(self):
        columns = """app_type,provider_id,model,request_model,pricing_model,input_token_semantics,
                     input_tokens,output_tokens,cache_read_tokens,cache_creation_tokens"""
        self.execute(self.cc,'create table proxy_request_logs(request_id,session_id,created_at,'+columns+')')
        self.execute(self.cc,'create table usage_daily_rollups(date,request_count,'+columns+')')
        self.execute(self.cc,'create table model_pricing(model,name,i,o,r,w)')
        self.state = self.home/'.codex/state_5.sqlite'
        self.execute(self.state,'create table threads(id,cwd,git_origin_url)')
        self.t = c.stamp('2026-11-01T07:15:00Z')
        self.day = '2026-11-01'
        for sid in ('s1','s2'):
            self.execute(self.state,'insert into threads values(?,?,null)',(sid,str(self.work/sid)))

    def request(self, key, sid, i=7, app='codex', model='m', offset=0, r=0):
        self.execute(self.cc,"insert into proxy_request_logs values(?,?,?,?,'provider',?,null,'',1,?,0,?,0)",
                     (key,sid,self.t+offset,app,model,i,r))

    def compress(self, key, day=None):
        day = day or self.day
        a,m,i,r = self.execute(self.cc,"select app_type,model,input_tokens,cache_read_tokens from proxy_request_logs where request_id=?",(key,))[0]
        self.execute(self.cc,'delete from proxy_request_logs where request_id=?',(key,))
        where = 'where date=? and app_type=? and model=?'
        if self.execute(self.cc,'select 1 from usage_daily_rollups '+where,(day,a,m)):
            self.execute(self.cc,'update usage_daily_rollups set request_count=request_count+1,input_tokens=input_tokens+?,cache_read_tokens=cache_read_tokens+? '+where,(i,r,day,a,m))
        else:
            self.execute(self.cc,"insert into usage_daily_rollups values(?,1,?,'provider',?,'','',1,?,0,?,0)",(day,a,m,i,r))

    def test_cc_batch_dst_and_old_version(self):
        self.seed_cc()
        self.request('1','s1',9,r=2)
        self.request('2','s2',0,offset=3600)
        self.request('3','s1',8,offset=7200)
        snap = self.run_collect()
        self.assertEqual(sum(r[4] for r in snap['rows']),3)
        self.assertEqual(sum(r[5] for r in snap['rows']),15)
        self.compress('1')
        first = self.run_collect(zone='Pacific/Honolulu')
        self.assertEqual(len(first['rows']),3)
        self.assertEqual({r[0] for r in first['rows'] if not r[3]}, {self.day})
        self.assertEqual({r[0] for r in first['rows'] if r[3]}, {'2026-10-31'})
        self.compress('2')
        self.compress('3')
        end = self.run_collect()
        self.assertEqual(len(end['rows']),2)
        self.assertTrue(all(r[3]=='' and r[11] for r in end['rows']))
        self.assertEqual(sorted(r[4:9] for r in end['rows']),[[1,0,0,0,0],[2,15,0,2,0]])
        self.assertEqual(self.run_collect()['rows'],end['rows'])
        self.assertEqual(self.query('select count(*) from cc_req_evidence'),[(0,)])
        self.query("update baseline set data=data||' ' where id=1")
        restored = self.run_collect()
        self.assertEqual(self.query('select gen from project_meta_state'),[(2,)])
        self.assertEqual(len(restored['rows']),1)
        self.assertEqual(restored['rows'][0][11],'')
        self.assertEqual(restored['rows'][0][4:9],[3,15,0,2,0])

    def test_unresolved_across_lock_and_gc(self):
        self.seed_cc()
        self.request('a','s1')
        self.request('b','missing')
        self.request('live','s2',offset=3600)
        now = 2000000000
        with closing(sqlite3.connect(self.state)) as lock, patch.object(c.time,'time',return_value=now):
            lock.execute('begin exclusive')
            self.assertFalse(self.run_collect()['projects'])
            self.compress('a')
            self.compress('b')
            self.assertFalse(self.run_collect()['projects'])
            self.assertEqual(self.query('select count(*) from cc_req_evidence where matched_date is not null'),[(2,)])
            lock.rollback()
            for _ in range(3):
                snap = self.run_collect()
                self.assertEqual(sum(r[4] for r in snap['rows'] if r[11]),2)
                self.assertEqual(self.query('select sum(cnt) from cc_confirmed_shards'),[(1,)])
        with patch.object(c.time,'time',return_value=now+90*p.DAY-1):
            self.run_collect()
            self.assertEqual(self.query('select count(*) from cc_req_evidence'),[(2,)])
        with patch.object(c.time,'time',return_value=now+90*p.DAY):
            self.run_collect()
            self.assertEqual(self.query('select first_gone_at from cc_req_evidence'),[(None,)])

    def test_cc_reject_mismatch_and_reappearance(self):
        self.seed_cc()
        self.request('r','s1')
        self.request('t','s2',offset=60)
        self.run_collect()
        self.compress('r')
        self.assertTrue(self.run_collect()['projects'])
        self.request('r','s1')
        reappeared = self.run_collect()
        self.assertFalse(next(r for r in reappeared['rows'] if not r[3])[11])
        self.execute(self.cc,"delete from proxy_request_logs where request_id='r'")
        self.assertIn('CC Switch 快照回退', self.run_collect()['warnings'])
        self.assertEqual(self.query('select count(*) from cc_req_evidence'),[(2,)])
        self.compress('t')
        self.execute(self.cc,'update usage_daily_rollups set request_count=3,input_tokens=999')
        self.assertFalse(self.run_collect()['projects'])
        self.assertEqual(self.query('select frozen from cc_prev_rollups'),[(1,)])

    def test_cache_evidence_follows_project_splits_not_cc_or_remote(self):
        self.seed_cc()
        model = 'claude-sonnet-4-6'
        self.request('cc', 's1', 25, app='claude', model=model, r=17)
        records = []
        for n, (folder, read, write) in enumerate([('one', 11, 12), ('two', 21, 22), ('two', 30, 0)]):
            usage = dict(input_tokens=3, output_tokens=4, cache_read_input_tokens=read,
                         cache_creation_input_tokens=write)
            if n == 1:
                usage['cache_creation'] = dict(ephemeral_5m_input_tokens=7, ephemeral_1h_input_tokens=15)
            if n == 2:
                del usage['input_tokens']
            records.append(dict(type='assistant', timestamp=self.t + n + 1, sessionId='s1',
                                cwd=str(self.work / folder), message=dict(id='m' + str(n), model=model, usage=usage)))
        path = self.write('.claude/projects/demo/s1.jsonl', '\n'.join(map(json.dumps, records)))
        os.utime(path, (self.t + 10, self.t + 10))
        snap = self.run_collect()
        self.assertEqual(sum(row[7] for row in snap['rows']), 79)
        trusted = {snap['projects'][row[11]]['name']: row[12:] for row in snap['rows'] if len(row) == 14}
        self.assertEqual(trusted, {'one': [11, 0], 'two': [21, 7]})
        self.assertEqual(len(next(row for row in snap['rows'] if row[7] == 17)), 12)
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("insert into remote_sources(id,name,kind) values('srv','Demo','snapshot')")
            db.execute("insert into remote_events values('srv','key',?,?,?,?,?,?,?,?)",
                       (self.t, c.digest('s1'), model, 1, 2, 3, 4, 'claude'))
        remote = next(row for row in self.run_collect()['rows'] if row[9] == 'srv')
        self.assertEqual(len(remote), 12)
        with patch.object(c, 'load_projects', side_effect=ImportError), redirect_stdout(StringIO()) as out:
            c.main(c.ZoneInfo('UTC'))
        unassigned = json.loads(out.getvalue())['rows']
        self.assertEqual([row[12:] for row in unassigned if len(row) == 14], [[32, 7]])

    def test_cc_message_and_tail_same_day(self):
        self.seed_cc()
        self.chat('multi',[('a',self.work/'a'),('b',self.work/'b')])
        self.t = 1700000000
        self.request('session:a','multi',1,'claude','demo')
        result = self.run_collect()
        self.assertEqual({result['projects'][r[11]]['name']:r[5] for r in result['rows']},{'a':1,'b':2})
        self.request('session:b','multi',2,'claude','demo',1)
        result = self.run_collect()
        self.assertEqual({result['projects'][r[11]]['name']:r[5] for r in result['rows']},{'a':1,'b':2})
        self.assertEqual(self.query('select count(*) from tail'),[(0,)])

    def test_legacy_shard_tier_folds_to_false(self):
        self.seed_cc()
        self.execute(self.cc, "insert into usage_daily_rollups values(?,2,'opencode','provider','demo-model','','',1,400001,0,0,0)", (self.day,))
        self.run_collect()
        pid = 'a' * 16
        with closing(sqlite3.connect(self.ledger)) as db, db:
            bucket = db.execute('select bucket_key from cc_prev_rollups').fetchone()[0]
            db.execute("insert into cc_confirmed_shards values(?,?,0,?,1,200000,0,0,0,'opencode','demo-model')", (self.day, bucket, pid))
            db.execute("insert into cc_confirmed_shards values(?,?,1,?,1,200001,0,0,0,'opencode','demo-model')", (self.day, bucket, pid))
        rows = self.run_collect()['rows']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][4:12], [2, 400001, 0, 0, 0, 'local', False, pid])

    def test_remote_rows_unassigned_and_old_schema(self):
        import remote
        self.chat('sid', [('m', self.work / '本地项目')])
        self.run_collect()
        sid_hash = c.digest('sid')
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute('create table if not exists gcp_cache(id integer primary key, signature text, data text)')
            db.execute('create table if not exists gcp_remote(id primary key,t,sid,model,i,o,r,w,app)')
            db.execute('insert or replace into gcp_cache values(1,?,?)', ('sig', json.dumps({
                c.digest('claude:sid:remote-cache'): [1700000000, sid_hash, 'demo', 3, 1, 0, 0]
            })))
            db.execute('insert or replace into gcp_remote values(?,?,?,?,?,?,?,?,?)',
                       (c.digest('claude:sid:remote-row'), 1700000001, sid_hash, 'demo-v2', 7, 2, 0, 0, 'claude'))
            db.execute("delete from meta where key='legacy_gcp_migrated'")
            remote.add_source(db, {'name': 'GPU 节点', 'kind': 'snapshot'})
            custom_id = c.list_remote_sources(db)[-1]['id']
            remote.import_snapshot(db, {'events': {
                c.digest('claude:sid:gpu-evt'): [1700000002, sid_hash, 'demo-gpu', 11, 4, 0, 0, 'claude']
            }}, source_id=custom_id)
        snap = self.run_collect()
        local_rows = [r for r in snap['rows'] if r[9] == 'local']
        remote_rows = [r for r in snap['rows'] if r[9] != 'local']
        self.assertEqual(len(local_rows), 1)
        self.assertTrue(local_rows[0][11])
        self.assertEqual(len(remote_rows), 3)
        self.assertEqual({r[9] for r in remote_rows}, {'legacy-gcp', custom_id})
        for r in remote_rows:
            self.assertEqual(r[10], False)
            self.assertEqual(r[11], '')
        self.assertEqual(sum(sum(r[5:9]) for r in snap['rows']), 1 + 4 + 9 + 15)
        self.assertEqual(sum(r[4] for r in snap['rows']), 4)
        for table, fields in {'baseline': 'id data', 'tail': 'id t app model sid i o r w', 'scanned': 'id modified',
                              'gcp_cache': 'id signature data', 'gcp_remote': 'id t sid model i o r w app'}.items():
            self.assertEqual([r[1] for r in self.query('pragma table_info(' + table + ')')], fields.split())

    def test_isolated_cli(self):
        self.chat('sid',[('m', self.work/'演示')])
        bundle = self.home/'app'
        bundle.mkdir()
        for name in ('collect.py','projects.py','remote.py','remote_agent.py','agent_catalog.py','builtin_prices.json'):
            shutil.copy(Path(c.__file__).with_name(name),bundle/name)
        def run(*args):
            data = subprocess.check_output([sys.executable,'-IB',str(bundle/'collect.py'),*args],cwd='/tmp')
            self.assertTrue(data.isascii())
            snap = json.loads(data)
            self.assertEqual(snap['rows'][0][4:9],[1,1,0,0,0])
            return snap
        self.assertTrue(run('UTC')['projects'])
        remote_list = json.loads(subprocess.check_output([sys.executable, '-IB', str(bundle / 'remote.py'), 'list'], cwd='/tmp'))
        self.assertTrue(remote_list['ok'])
        self.assertEqual(remote_list['sources'], [])
        self.chat('sonnet',[('m2', self.work/'演示')])
        p_sonnet = self.home / '.claude/projects/demo/sonnet.jsonl'
        p_sonnet.write_text(p_sonnet.read_text(encoding='utf-8').replace('"demo"', '"claude-sonnet-4-6"'), encoding='utf-8')
        snap_bi = json.loads(subprocess.check_output([sys.executable, '-IB', str(bundle / 'collect.py'), 'UTC'], cwd='/tmp'))
        self.assertEqual(snap_bi['prices']['claude-sonnet-4-6'], [3.0, 15.0, 0.3, 3.75])
        p_sonnet.unlink()
        for args in [('--no-project-labels',),('local','--no-project-labels')]:
            self.assertTrue(run(*args)['projects'])
            db = self.home/'Library/Application Support/TokenBar/usage.sqlite'
            self.assertFalse(self.execute(db,'select * from project_labels'))
        original = (bundle/'projects.py').read_text(encoding='utf-8')
        (bundle/'projects.py').unlink()
        for value in (None,'raise ValueError()',original+'\ndef annotate(*args): raise ValueError()'):
            if value:
                self.write(bundle/'projects.py',value)
            snap = run('UTC')
            self.assertEqual(snap['projects'],{})
            self.assertEqual(snap['rows'][0][9:],['local',False,''])
            self.assertTrue(snap['warnings'])

    def test_cut_regression_and_missing_cc(self):
        self.seed_cc()
        self.request('1','s1')
        self.request('2','s2',offset=90)
        start = self.run_collect()
        facts = self.query('select * from cc_req_evidence')
        self.execute(self.cc,'update proxy_request_logs set created_at=created_at-3600')
        self.assertEqual(self.run_collect()['rows'],start['rows'])
        self.cc.unlink()
        self.assertEqual(self.run_collect()['rows'],start['rows'])
        self.assertEqual(self.query('select * from cc_req_evidence'),facts)

    def test_one_token_mismatch_freezes_only_original_key(self):
        self.seed_cc()
        self.request('1','s1')
        self.request('2','s2')
        self.execute(self.cc,"update proxy_request_logs set provider_id='second' where request_id='2'")
        self.run_collect()
        self.compress('1')
        self.execute(self.cc,'update usage_daily_rollups set input_tokens=input_tokens+1')
        self.execute(self.cc,"delete from proxy_request_logs where request_id='2'")
        self.execute(self.cc,"insert into usage_daily_rollups values(?,1,'codex','second','m','','',1,7,0,0,0)",(self.day,))
        snap = self.run_collect()
        self.assertEqual(sorted((bool(r[11]),r[5]) for r in snap['rows']),[(False,8),(True,7)])
        self.assertEqual(self.query('select sum(frozen) from cc_prev_rollups'),[(1,)])
        self.execute(self.cc,"update usage_daily_rollups set input_tokens=3 where provider_id='second'")
        self.assertFalse(self.run_collect()['projects'])

    def test_local_common_dir_and_invalid_pointer(self):
        common = self.work/'repo/.git'
        common.mkdir(parents=True)
        self.write(self.work/'linked/.git','gitdir: ../repo/.git/worktrees/linked')
        self.write(common/'worktrees/linked/commondir','../..')
        self.assertEqual(p.identity(str(self.work/'repo'))[0],p.identity(str(self.work/'linked'))[0])
        with patch.object(p, 'local_file',side_effect=AssertionError):
            with self.assertRaises(ValueError):
                p.git_pointer(common, r'\\host\share')
        self.write(self.work/'separate/.git','gitdir: ../repo/.git/worktrees/separate')
        (common/'worktrees/separate').mkdir()
        self.assertNotEqual(p.identity(str(self.work/'repo'))[0],p.identity(str(self.work/'separate'))[0])

    def test_old_cc_and_metadata_failure_independence(self):
        self.seed_cc()
        self.request('r','s1')
        self.execute(self.cc,'alter table proxy_request_logs rename column provider_id to legacy_provider')
        self.write('.gemini/antigravity/conversation_summaries.db','invalid database')
        result = self.run_collect()
        self.assertEqual(result['rows'][0][4:9],[1,7,0,0,0])
        self.assertTrue(result['rows'][0][11])
        self.assertIn('项目元数据 agy',result['warnings'])
        self.assertIn('项目归档暂不可用',result['warnings'])
        self.assertFalse(self.query('select * from cc_req_evidence'))

    def test_match_rejects_non_unique_or_impossible_dates(self):
        nums = (1,1,2,3,4)
        changes = [('2026-11-01',nums),('2026-11-02',nums)]
        t = c.stamp('2026-11-02T01:00:00Z')
        self.assertIsNone(p.match_dates(changes,[('a',t,nums),('b',t,nums)]))
        self.assertIsNone(p.match_dates(changes,[('a',t-10*p.DAY,nums),('b',t,nums)]))
        self.assertIsNone(p.match_dates([('2026-11-01',(-1,0,0,0,0))],[]))


class CodexAndScanStateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.cache = self.home / 'cache'
        self.cc = self.home / 'cc.db'
        self.oc = self.home / 'oc.db'
        self.ledger = self.cache / 'usage.sqlite'
        ctx = patch.multiple(c, HOME=self.home, ROOT=self.cache, CC=self.cc, OC=self.oc, warnings=set())
        ctx.start()
        self.addCleanup(ctx.stop)
        env = patch.dict(os.environ, HOME=str(self.home), TOKENBAR_AGY_DIR='', TOKENBAR_ARCHIVE_INDEX='')
        env.start()
        self.addCleanup(env.stop)

    def write_lines(self, rel, items, trailing_newline=True):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        body = '\n'.join(item if isinstance(item, str) else json.dumps(item) for item in items)
        if trailing_newline:
            body += '\n'
        path.write_text(body, encoding='utf-8')
        return path

    def run_collect(self, zone='UTC'):
        with redirect_stdout(StringIO()) as out:
            c.main(c.ZoneInfo(zone))
        return json.loads(out.getvalue())

    def test_cache_evidence_rescan_hot_cache_and_replacement(self):
        rel = '.codex/sessions/cache.jsonl'
        def record(key, ts, read, write=0):
            return dict(type='token_usage_record', timestamp=ts, payload=dict(
                thread_id='s', response_id=key, model='gpt-5.4',
                usage=dict(input_tokens=100, output_tokens=2, cached_input_tokens=read, cache_write_input_tokens=write)))
        path = self.write_lines(rel, [record('a', 110, 80), record('b', 111, 40, 5), record('c', 112, 120)])
        first = self.run_collect()['rows'][0]
        self.assertEqual(first[7:9], [240, 5])
        self.assertEqual(first[12:], [80, 0])
        self.assertEqual(self.run_collect()['rows'], [first])
        # Upgrade without raw evidence cannot confer eligibility on orphaned history.
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute('delete from tail_cache_evidence')
            db.execute("update scan_state set parser_version=2 where app='codex'")
            db.execute("insert into tail values('old',101,'codex','gpt-5.4',?,1,1,11,0)", (c.digest('s'),))
        upgraded = self.run_collect()['rows'][0]
        self.assertEqual(upgraded[7], 251)
        self.assertEqual(upgraded[12:], [80, 0])
        self.write_lines(rel, [record('a', 115, 15), record('a', 115, 55, 4), record('a', 109, 40)])
        self.assertEqual(len(self.run_collect()['rows'][0]), 12)
        self.write_lines(rel, [record('a', 116, 35)])
        self.assertEqual(self.run_collect()['rows'][0][12:], [35, 0])
        path.unlink()
        self.assertEqual(self.run_collect()['rows'][0][12:], [35, 0])
        self.cc.touch()
        with patch.object(c, 'history', return_value=([], {'codex': 200}, {}, [])):
            self.assertEqual(self.run_collect()['rows'], [])
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual(db.execute('select count(*) from tail_cache_evidence').fetchone()[0], 0)

    def test_cache_evidence_requires_known_native_fields(self):
        usage = dict(input_tokens=8, output_tokens=1, cache_read_input_tokens=20, cache_creation_input_tokens=5)
        check = c._AGENT.verified_cache_counts
        self.assertEqual(check('claude', 'claude-sonnet-4-6', usage), (20, 0))
        short = dict(usage, cache_creation=dict(ephemeral_5m_input_tokens=5))
        self.assertEqual(check('claude', 'claude-sonnet-4-6', short), (20, 5))
        self.assertEqual(check('claude', 'claude-sonnet-4-6', dict(short, cache_read_input_tokens=True)), (0, 5))
        self.assertEqual(check('claude', 'claude-sonnet-4-6', dict(short, cached_input_tokens=20)), (0, 0))
        self.assertEqual(check('claude', 'claude-', short), (0, 0))
        self.assertEqual(check('codex', 'gpt-5.4', dict(usage, cached_input_tokens=4)), (0, 0))
        self.assertEqual(check('claude', 'other', usage), (0, 0))
        self.assertEqual(check('codebuddy', 'claude-sonnet-4-6', usage), (0, 0))
        self.assertEqual(check('claude', 'claude-sonnet-4-6', dict(usage, cache_creation={})), (20, 0))
        self.assertEqual(check('claude', 'claude-sonnet-4-6', dict(usage, input_tokens=True)), (0, 0))
        self.assertEqual(check('codex', 'gpt-5.4', dict(input_tokens=10, output_tokens=1, cached_input_tokens=8.5)), (0, 0))
        self.write_lines('.codex/sessions/legacy.jsonl', [
            dict(type='turn_context', timestamp=100, payload=dict(turn_id='t', model='gpt-5.4')),
            dict(type='event_msg', timestamp=110, payload=dict(type='token_count', info=dict(
                total_token_usage=dict(input_tokens=20, output_tokens=1, cached_input_tokens=10)))),
        ])
        legacy = self.run_collect()['rows'][0]
        self.assertEqual((len(legacy), legacy[7]), (12, 10))

    def test_preview_cache_upgrade_preserves_ledger_without_unverified_amounts(self):
        record = dict(type='assistant', timestamp=110, sessionId='s', message=dict(
            id='m', model='claude-sonnet-4-6', usage=dict(input_tokens=8, output_tokens=1,
                cache_read_input_tokens=20, cache_creation_input_tokens=5)))
        path = self.write_lines('.claude/projects/demo/session.jsonl', [record])
        before = self.run_collect()['rows'][0]
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("delete from meta where key='cache_evidence_v2'")
            db.execute("update scan_state set parser_version=4 where app='claude'")
            db.execute('update tail_cache_evidence set verified_write=5')
        after = self.run_collect()['rows'][0]
        self.assertEqual(after[:12], before[:12])
        self.assertEqual(after[12:], [20, 0])
        path.unlink()
        self.assertEqual(self.run_collect()['rows'], [after])
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("delete from meta where key='cache_evidence_v2'")
            db.execute('update tail_cache_evidence set verified_write=5')
        self.assertEqual(self.run_collect()['rows'], [before[:12]])

    def test_codex_recursive_discovery_and_legacy_token_count(self):
        rel = '.codex/multica-sessions/a/b/c/2026/08/14/rollout-2026-08-14-11111111-1111-1111-1111-111111111111.jsonl'
        meta_sid = '22222222-2222-2222-2222-222222222222'
        self.write_lines(rel, [
            dict(type='session_meta', timestamp=100, payload=dict(id=meta_sid)),
            dict(type='turn_context', timestamp=101, payload=dict(turn_id='t1', model='gpt-5-codex')),
            dict(type='event_msg', timestamp=150, payload=dict(type='token_count', info=None)),
            dict(type='event_msg', timestamp=190, payload=dict(type='token_count', info=dict(
                last_token_usage=dict(input_tokens=100, cached_input_tokens=40, cache_write_input_tokens=10, output_tokens=20),
                total_token_usage=dict(input_tokens=100, cached_input_tokens=40, cache_write_input_tokens=10, output_tokens=20),
            ))),
            # Duplicate total_token_usage must be skipped.
            dict(type='event_msg', timestamp=210, payload=dict(type='token_count', info=dict(
                last_token_usage=dict(input_tokens=100, cached_input_tokens=40, cache_write_input_tokens=10, output_tokens=20),
                total_token_usage=dict(input_tokens=100, cached_input_tokens=40, cache_write_input_tokens=10, output_tokens=20),
            ))),
            # First post-cut event must record only delta from pre-cut baseline.
            dict(type='event_msg', timestamp=250, payload=dict(type='token_count', info=dict(
                last_token_usage=dict(input_tokens=80, cached_input_tokens=20, cache_write_input_tokens=5, output_tokens=15),
                total_token_usage=dict(input_tokens=180, cached_input_tokens=60, cache_write_input_tokens=15, output_tokens=35),
            ))),
        ])
        self.cache.mkdir(exist_ok=True)
        with closing(sqlite3.connect(self.ledger)) as db:
            db.executescript('create table tail(id primary key,t,app,model,sid,i,o,r,w); create table scanned(id primary key,modified);')
            pending = {}
            detected = c.scan(db, {'codex': 200}, pending, warnings_set=set())
        self.assertEqual(detected, ['codex'])
        rows = pending['files'][0]['tail']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][3], 'gpt-5-codex')
        self.assertEqual(rows[0][4], c.digest(meta_sid))
        self.assertEqual(rows[0][5:9], (55, 15, 20, 5))

    def test_codex_missing_model_fallback_and_mismatch(self):
        self.write_lines('.codex/sessions/2026/12/01/r.jsonl', [
            dict(type='session_meta', timestamp=100, payload=dict(id='s1')),
            dict(type='turn_context', timestamp=101, payload=dict(turn_id='t1', model='gpt-5-alpha')),
            dict(type='token_usage_record', timestamp=110, payload=dict(
                thread_id='s1', turn_id='t1', response_id='r1',
                usage=dict(input_tokens=50, cached_input_tokens=10, output_tokens=5),
            )),
            # Unknown turn_id must NOT borrow prior turn's model.
            dict(type='token_usage_record', timestamp=120, payload=dict(
                thread_id='s1', turn_id='t-missing', response_id='r2',
                usage=dict(input_tokens=30, cached_input_tokens=0, output_tokens=4),
            )),
        ])
        snap = self.run_collect()
        self.assertIn('codex', snap['warnings'])
        by_model = {r[2]: r[4:9] for r in snap['rows']}
        self.assertEqual(by_model['gpt-5-alpha'], [1, 40, 5, 10, 0])
        self.assertEqual(by_model['unknown'], [1, 30, 4, 0, 0])

    def test_codex_forked_session_and_cumulative_divergence(self):
        # Pure forked legacy session with inherited parent total_token_usage + cumulative reset.
        self.write_lines('.codex/sessions/forked.jsonl', [
            dict(type='session_meta', timestamp=100, payload=dict(id='f1', forked_from_id='parent')),
            dict(type='turn_context', timestamp=101, payload=dict(turn_id='t1', model='m1')),
            dict(type='event_msg', timestamp=110, payload=dict(type='token_count', info=dict(
                last_token_usage=dict(input_tokens=100, cached_input_tokens=20, output_tokens=10),
                total_token_usage=dict(input_tokens=10000000, cached_input_tokens=9000000, output_tokens=50000),
            ))),
            # Reset cumulative counter -> uses last_token_usage with new reset_gen.
            dict(type='event_msg', timestamp=120, payload=dict(type='token_count', info=dict(
                last_token_usage=dict(input_tokens=60, cached_input_tokens=10, output_tokens=5),
                total_token_usage=dict(input_tokens=60, cached_input_tokens=10, output_tokens=5),
            ))),
        ])
        # Mixed forked session where total_token_usage diverges from new thread_token_usage.
        self.write_lines('.codex/sessions/mixed_fork.jsonl', [
            dict(type='session_meta', timestamp=200, payload=dict(id='f2', forked_from_id='parent')),
            dict(type='turn_context', timestamp=201, payload=dict(turn_id='t1', model='m2')),
            dict(type='token_usage_record', timestamp=210, payload=dict(
                thread_id='f2', turn_id='t1', response_id='nr1', model='m2',
                usage=dict(input_tokens=70, cached_input_tokens=10, output_tokens=8),
                thread_token_usage=dict(input_tokens=5000, cached_input_tokens=4000, output_tokens=500),
            )),
            dict(type='event_msg', timestamp=211, payload=dict(type='token_count', info=dict(
                last_token_usage=dict(input_tokens=70, cached_input_tokens=10, output_tokens=8),
                total_token_usage=dict(input_tokens=999999, cached_input_tokens=888888, output_tokens=7777),
            ))),
        ])
        snap = self.run_collect()
        self.assertEqual(snap['warnings'], [])
        by_model = {r[2]: r[4:9] for r in snap['rows']}
        self.assertEqual(by_model['m1'], [2, 130, 15, 30, 0])
        self.assertEqual(by_model['m2'], [1, 60, 8, 10, 0])

    def test_codex_format_switch_preserves_prefix_and_cleans_mirror(self):
        rel = '.codex/sessions/switch.jsonl'
        base = [
            dict(type='session_meta', timestamp=100, payload=dict(id='sw1')),
            dict(type='turn_context', timestamp=101, payload=dict(turn_id='t1', model='m1')),
            dict(type='event_msg', timestamp=110, payload=dict(type='token_count', info=dict(
                last_token_usage=dict(input_tokens=100, cached_input_tokens=0, output_tokens=10),
                total_token_usage=dict(input_tokens=100, cached_input_tokens=0, output_tokens=10),
            ))),
            dict(type='event_msg', timestamp=120, payload=dict(type='token_count', info=dict(
                last_token_usage=dict(input_tokens=200, cached_input_tokens=0, output_tokens=20),
                total_token_usage=dict(input_tokens=300, cached_input_tokens=0, output_tokens=30),
            ))),
        ]
        path = self.write_lines(rel, base)
        snap1 = self.run_collect()
        self.assertEqual(sum(r[4] for r in snap1['rows']), 2)
        self.assertEqual(sum(r[5] for r in snap1['rows']), 300)

        extended = base + [
            dict(type='token_usage_record', timestamp=121, payload=dict(
                thread_id='sw1', turn_id='t1', response_id='rb', model='m1',
                usage=dict(input_tokens=200, cached_input_tokens=0, output_tokens=20),
            )),
            dict(type='token_usage_record', timestamp=130, payload=dict(
                thread_id='sw1', turn_id='t1', response_id='rc', model='m1',
                usage=dict(input_tokens=400, cached_input_tokens=0, output_tokens=40),
            )),
            dict(type='event_msg', timestamp=131, payload=dict(type='token_count', info=dict(
                last_token_usage=dict(input_tokens=400, cached_input_tokens=0, output_tokens=40),
                total_token_usage=dict(input_tokens=700, cached_input_tokens=0, output_tokens=70),
            ))),
        ]
        self.write_lines(rel, extended)
        os.utime(path, (path.stat().st_atime, path.stat().st_mtime + 2))
        snap2 = self.run_collect()
        self.assertEqual(sum(r[4] for r in snap2['rows']), 3)
        self.assertEqual(sum(r[5] for r in snap2['rows']), 700)
        self.assertEqual(sum(r[6] for r in snap2['rows']), 70)

        # Third run unchanged must not reopen file and must keep totals identical.
        with closing(sqlite3.connect(self.ledger)) as db:
            pending = {}
            with patch.object(Path, 'open', side_effect=AssertionError('should not reopen unchanged file')):
                c.scan(db, {}, pending, warnings_set=set())
            self.assertEqual(pending['files'], [])
        snap3 = self.run_collect()
        self.assertEqual(snap3['rows'], snap2['rows'])

    def test_scan_state_persistent_warning_no_reread_and_pending_tail(self):
        bad_rel = '.claude/projects/d/bad.jsonl'
        good_line = json.dumps(dict(type='assistant', timestamp=100, sessionId='s1',
                                    message=dict(id='m1', model='m', usage=dict(input_tokens=10, output_tokens=2))))
        self.write_lines(bad_rel, [good_line, '{broken'])
        snap1 = self.run_collect()
        self.assertIn('claude', snap1['warnings'])
        self.assertEqual(sum(r[5] for r in snap1['rows']), 10)
        # Global warnings must stay untouched (per-snapshot isolation).
        self.assertEqual(c.warnings, set())

        # Second run: warning persists from scan_state without reopening the file.
        run_w = set()
        with closing(sqlite3.connect(self.ledger)) as db:
            pending = {}
            with patch.object(Path, 'open', side_effect=AssertionError('must not reread unchanged partial file')):
                c.scan(db, {}, pending, warnings_set=run_w)
        self.assertIn('claude', run_w)

        # Incomplete trailing line without newline -> pending_tail, no warning.
        part_rel = '.claude/projects/d/part.jsonl'
        part_path = self.write_lines(part_rel, [good_line, '{"type":"assistant","partial":'], trailing_newline=False)
        snap_part = self.run_collect()
        with closing(sqlite3.connect(self.ledger)) as db:
            st = db.execute("select status from scan_state where file_id=?", (c.digest(str(part_path)),)).fetchone()
            self.assertEqual(st, ('pending_tail',))
        # Completing the line clears pending_tail and parses cleanly.
        m2_line = json.dumps(dict(type='assistant', timestamp=110, sessionId='s1',
                                  message=dict(id='m2', model='m', usage=dict(input_tokens=5, output_tokens=1))))
        self.write_lines(part_rel, [good_line, m2_line], trailing_newline=True)
        os.utime(part_path, (part_path.stat().st_atime, part_path.stat().st_mtime + 2))
        snap_done = self.run_collect()
        self.assertEqual(sum(r[5] for r in snap_done['rows']), 15)

        # Bumping parser version forces re-scan with unchanged mtime_ns.
        with patch.dict(c.PARSER_VERSIONS, {'claude': 99}), closing(sqlite3.connect(self.ledger)) as db:
            pending = {}
            c.scan(db, {}, pending, warnings_set=set())
            self.assertEqual(len(pending['files']), 2)

        # OSError during open does not advance scan_state.
        err_rel = '.claude/projects/d/ioerr.jsonl'
        err_path = self.write_lines(err_rel, [good_line])
        real_open = Path.open
        def fail_io(self_p, *args, **kwargs):
            if self_p == err_path:
                raise OSError('transient read error')
            return real_open(self_p, *args, **kwargs)
        with patch.object(Path, 'open', fail_io):
            snap_err = self.run_collect()
        self.assertIn('claude', snap_err['warnings'])
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertIsNone(db.execute('select 1 from scan_state where file_id=?', (c.digest(str(err_path)),)).fetchone())

        # Concurrent generation bump during scan causes stale bundle to be skipped by snapshot().
        real_scan = c.scan
        def racing_scan(db_arg, cut_arg, pending_arg, **kwargs):
            res = real_scan(db_arg, cut_arg, pending_arg, **kwargs)
            db_arg.execute("update scan_state set generation=generation+5 where file_id=?", (c.digest(str(part_path)),))
            db_arg.commit()
            return res
        with closing(sqlite3.connect(self.ledger)) as db:
            before_gen = db.execute("select generation from scan_state where file_id=?", (c.digest(str(part_path)),)).fetchone()[0]
        with patch.dict(c.PARSER_VERSIONS, {'claude': 100}), patch.object(c, 'scan', racing_scan):
            self.run_collect()
        with closing(sqlite3.connect(self.ledger)) as db:
            after_gen, after_ver = db.execute(
                "select generation, parser_version from scan_state where file_id=?", (c.digest(str(part_path)),)
            ).fetchone()
        self.assertEqual(after_gen, before_gen + 5)
        self.assertNotEqual(after_ver, 100)

        # Verify legacy table column layouts remain unchanged.
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual([r[1] for r in db.execute('pragma table_info(tail)')], 'id t app model sid i o r w'.split())
            self.assertEqual([r[1] for r in db.execute('pragma table_info(scanned)')], 'id modified'.split())


class BuiltinPricingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.cache = self.home / 'cache'
        self.cc = self.home / 'cc.db'
        self.oc = self.home / 'oc.db'
        ctx = patch.multiple(c, HOME=self.home, ROOT=self.cache, CC=self.cc, OC=self.oc, warnings=set())
        ctx.start()
        self.addCleanup(ctx.stop)
        env = patch.dict(os.environ, HOME=str(self.home), TOKENBAR_AGY_DIR='', TOKENBAR_ARCHIVE_INDEX='')
        env.start()
        self.addCleanup(env.stop)

    def test_builtin_prices_without_cc_switch(self):
        models, aliases = c.load_builtin_prices(set())
        rates, hit_aliases, canonical = c.resolve_pricing(
            ['claude-opus-5-5', 'claude-sonnet-4-6', 'gpt-5.6-luna', 'gemini-3.1-pro', 'claude-opus-4-6-thinking', 'mystery-high'],
            {}, models, aliases
        )
        self.assertEqual(rates['claude-opus-5-5'], [4.0, 20.0, 0.2, 5.0])
        self.assertEqual(rates['claude-sonnet-4-6'], [3.0, 15.0, 0.3, 3.75])
        self.assertEqual(rates['gpt-5.6-luna'], [0.2, 1.2, 0.02, 0.0])
        self.assertEqual(rates['gemini-3.1-pro'], [2.0, 12.0, 0.2, 0.0])
        self.assertNotIn('claude-opus-5-5', hit_aliases)
        self.assertEqual(hit_aliases['claude-opus-4-6-thinking'], 'claude-opus-4-6')
        self.assertEqual(canonical['claude-opus-4-6-thinking'], 'claude-opus-4-6')
        self.assertEqual(canonical['mystery-high'], 'mystery')
        self.assertNotIn('mystery-high', rates)

    def test_source_priority_and_corrupt_cc_pricing(self):
        bi_models = {'claude-opus-4-6': [5, 25, 0.5, 6.25], 'claude-opus-4-6-thinking': [9, 9, 9, 9], 'gpt-5.4': [2.5, 15, 0.25, 0]}
        cc_prices = {'claude-opus-4-6': [6, 30, 0.6, 7.5], 'gpt-5.4': [0, 0, 0, 0]}
        rates, hit_aliases, canonical = c.resolve_pricing(
            ['claude-opus-4-6-thinking', 'gpt-5.4'], cc_prices, bi_models, {}
        )
        # CC base price must beat builtin variant; all-zero CC row must fall back to builtin.
        self.assertEqual(rates['claude-opus-4-6-thinking'], [6.0, 30.0, 0.6, 7.5])
        self.assertEqual(hit_aliases['claude-opus-4-6-thinking'], 'claude-opus-4-6')
        self.assertEqual(canonical['claude-opus-4-6-thinking'], 'claude-opus-4-6')
        self.assertEqual(rates['gpt-5.4'], [2.5, 15.0, 0.25, 0.0])

        # Corrupt / NULL row in CC model_pricing must warn without dropping valid prices or history rows.
        with closing(sqlite3.connect(self.cc)) as db, db:
            db.execute('create table proxy_request_logs(request_id,session_id,created_at,app_type,model,input_token_semantics,input_tokens,output_tokens,cache_read_tokens,cache_creation_tokens)')
            db.execute('create table usage_daily_rollups(date,request_count,app_type,model,input_token_semantics,input_tokens,output_tokens,cache_read_tokens,cache_creation_tokens)')
            db.execute('create table model_pricing(model_id,display_name,input_cost_per_million,output_cost_per_million,cache_read_cost_per_million,cache_creation_cost_per_million)')
            db.execute("insert into usage_daily_rollups values('2026-12-29',1,'claude','claude-sonnet-4-6',0,100,20,0,0)")
            db.execute("insert into model_pricing values('good-model','Good','1','2','0.1','0')")
            db.execute("insert into model_pricing values('bad-null','Bad',NULL,'2','0','0')")
            db.execute("insert into model_pricing values('bad-nan','Bad','nan','2','0','0')")
            db.execute("insert into model_pricing values('zero-model','Zero','0','0','0','0')")
        w = set()
        rows, _, loaded_prices, _ = c.history(warnings_set=w)
        self.assertEqual(len(rows), 1)
        self.assertEqual(loaded_prices, {'good-model': [1.0, 2.0, 0.1, 0.0]})
        self.assertIn('CC Switch 部分价格异常', w)

    def test_missing_builtin_prices_degrades_safely(self):
        warn = set()
        real_read = Path.read_text
        def fail_builtin(self_p, *args, **kwargs):
            if self_p.name == 'builtin_prices.json':
                raise OSError('missing')
            return real_read(self_p, *args, **kwargs)
        with patch.object(Path, 'read_text', fail_builtin):
            models, aliases = c.load_builtin_prices(warn)
        self.assertEqual((models, aliases), ({}, {}))
        self.assertIn('内置价格表不可用', warn)


class PrefilterAndIsolationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.cache = self.home / 'cache'
        self.cc = self.home / 'cc.db'
        self.oc = self.home / 'oc.db'
        self.ledger = self.cache / 'usage.sqlite'
        ctx = patch.multiple(c, HOME=self.home, ROOT=self.cache, CC=self.cc, OC=self.oc, warnings=set())
        ctx.start()
        self.addCleanup(ctx.stop)
        env = patch.dict(os.environ, HOME=str(self.home), TOKENBAR_AGY_DIR='', TOKENBAR_ARCHIVE_INDEX='')
        env.start()
        self.addCleanup(env.stop)

    def test_full_line_prefilter_skips_unrelated_and_catches_late_usage(self):
        claude_path = self.home / '.claude/projects/d/big.jsonl'
        claude_path.parent.mkdir(parents=True, exist_ok=True)
        pad = 'x' * 600
        huge = 'z' * 120000
        unrelated = json.dumps(dict(type='user', content=huge))
        late_usage = json.dumps(dict(type='assistant', timestamp=100, sessionId='s1', padding=pad,
                                     message=dict(id='m1', model='m', usage=dict(input_tokens=11, output_tokens=2))))
        escaped_usage = (
            '{"type":"assistant","timestamp":110,"sessionId":"s1",'
            '"message":{"id":"m2","model":"m","\\u0075sage":{"input_tokens":7,"output_tokens":3}}}'
        )
        claude_path.write_text('\n'.join([unrelated, unrelated, late_usage, escaped_usage, '{broken']) + '\n', encoding='utf-8')

        codex_path = self.home / '.codex/sessions/2026/12/01/r.jsonl'
        codex_path.parent.mkdir(parents=True, exist_ok=True)
        codex_unrelated = json.dumps(dict(type='response_item', payload=huge))
        codex_meta = json.dumps(dict(type='session_meta', timestamp=100, payload=dict(id='cx1')))
        codex_turn = json.dumps(dict(type='turn_context', timestamp=101, payload=dict(turn_id='t1', model='gpt-5.4')))
        codex_rec = json.dumps(dict(type='token_usage_record', timestamp=102, payload=dict(
            thread_id='cx1', turn_id='t1', response_id='r1', model='gpt-5.4',
            usage=dict(input_tokens=20, cached_input_tokens=5, output_tokens=4),
        )))
        codex_tc = json.dumps(dict(type='event_msg', timestamp=103, payload=dict(
            type='token_count', info=dict(
                last_token_usage=dict(input_tokens=20, cached_input_tokens=5, output_tokens=4),
                total_token_usage=dict(input_tokens=20, cached_input_tokens=5, output_tokens=4),
            )
        )))
        codex_path.write_text('\n'.join([codex_unrelated, codex_meta, codex_turn, codex_rec, codex_tc]) + '\n', encoding='utf-8')

        self.cache.mkdir(exist_ok=True)
        warn = set()
        pending = {}
        with closing(sqlite3.connect(self.ledger)) as db:
            db.executescript('create table tail(id primary key,t,app,model,sid,i,o,r,w); create table scanned(id primary key,modified);')
            with patch.object(c.json, 'loads', wraps=json.loads) as mock_loads:
                c.scan(db, {}, pending, warnings_set=warn)
                # Huge unrelated lines must never hit json.loads (only 3 Claude + 4 Codex lines parsed).
                self.assertEqual(mock_loads.call_count, 7)
        self.assertIn('claude', warn)
        claude_bundle = next(b for b in pending['files'] if b['app'] == 'claude')
        codex_bundle = next(b for b in pending['files'] if b['app'] == 'codex')
        self.assertEqual(sum(r[5] for r in claude_bundle['tail']), 18)
        self.assertEqual(claude_bundle['state_row'][8], 1)  # {broken counted as bad
        self.assertEqual(len(codex_bundle['tail']), 1)
        self.assertEqual(codex_bundle['tail'][0][5:9], (15, 4, 5, 0))

    def test_opencode_row_isolation(self):
        with closing(sqlite3.connect(self.oc)) as db, db:
            db.execute('create table session_message(session_id,id,time_created,data,type)')
            good1 = json.dumps(dict(model=dict(id='m'), tokens=dict(input=10, output=2)))
            good3 = json.dumps(dict(model=dict(id='m'), tokens=dict(input=20, output=5)))
            db.execute("insert into session_message values('s','m1',1700000000000,?,'assistant')", (good1,))
            db.execute("insert into session_message values('s','m2',1700000001000,'{corrupt','assistant')")
            db.execute("insert into session_message values('s','m3',1700000002000,?,'assistant')", (good3,))
        with redirect_stdout(StringIO()) as out:
            c.main(c.ZoneInfo('UTC'))
        snap = json.loads(out.getvalue())
        self.assertIn('opencode', snap['warnings'])
        self.assertEqual(snap['rows'][0][4:7], [2, 30, 7])
