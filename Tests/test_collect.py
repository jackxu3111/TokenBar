import collect as c
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from contextlib import closing, redirect_stdout
from io import StringIO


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
                    self.assertEqual(rows[0][4:],[1,12,7,8,1])
                c.CC.touch()
                with patch.object(c,'history',return_value=(rows,{'opencode':1700000000},{},[])):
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
                db = remote.open_db(db_path)
                try:
                    added = remote.add_source(db, {'name': '阿里云测试机', 'kind': 'http', 'url': url, 'token': 'secret-tok'})
                    sid = added['id']
                    self.assertTrue(added['has_token'])
                    self.assertNotIn('secret-tok', json.dumps(added))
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
                    # Delete removes source and events.
                    remote.delete_source(db, sid)
                    self.assertEqual(c.list_remote_sources(db), [])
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
        self.assertEqual(cmd[:5], ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10'])
        self.assertIn('-p', cmd)
        self.assertIn('2222', cmd)
        self.assertIn('--', cmd)
        self.assertEqual(cmd[-2:], ['dev@gpu-box', 'python3 -'])
        self.assertIn('认证失败', remote._friendly_ssh_error('Permission denied (publickey).', 255))
        fake_payload = json.dumps({'schema': 'tokenbar.remote.v1', 'events': {
            c.digest('claude:s:1'): [1700000000, c.digest('s'), 'claude-sonnet-4-6', 5, 6, 7, 0, 'claude']
        }}).encode('utf-8')
        mock_proc = type('Proc', (), {'returncode': 0, 'stdout': fake_payload, 'stderr': b''})()
        with patch.object(remote.subprocess, 'run', return_value=mock_proc) as run_mock:
            data = remote.fetch_ssh({'target': 'dev@gpu-box', 'port': 22, 'python': 'python3'})
            self.assertEqual(len(data['events']), 1)
            self.assertTrue(run_mock.call_args.kwargs['input'])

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
