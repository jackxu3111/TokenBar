import collect as c
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO


class UsageTest(unittest.TestCase):
    def test_windows_orca_zone_switch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c, 'warnings', set()):
            home = Path(tmp)
            roaming = home / 'Roaming'
            logs = roaming / 'orca/agy-sessions/profile/brain/s1/.system_generated/logs'
            logs.mkdir(parents=True)
            record = dict(type='PLANNER_RESPONSE', created_at='2026-06-01T16:01:00Z',
                          step_index=1, model='demo', input_tokens=12, output_tokens=3)
            (logs / 'transcript_full.jsonl').write_text(json.dumps(record) + '\n')
            with patch.multiple(c, HOME=home, ROOT=home/'cache', CC=home/'cc.db', OC=home/'oc.db'), \
                    patch.object(c.sys, 'platform', 'win32'), patch.dict(c.os.environ, APPDATA=str(roaming)):
                for zone, day in [('Asia/Shanghai', '2026-06-02'), ('UTC', '2026-06-01')]:
                    with redirect_stdout(StringIO()) as out:
                        c.main(c.ZoneInfo(zone))
                    snap = json.loads(out.getvalue())
                    self.assertEqual(len(snap['rows']), 1)
                    self.assertEqual(snap['rows'][0][:3], [day, 'agy', 'demo'])
                    self.assertEqual(snap['rows'][0][4:9], [1, 12, 3, 0, 0])
                    self.assertRegex(snap['clock'], r'^\d{2}:\d{2}:\d{2}$')

    def test_cost_key(self):
        for name in ['opencode/deepseek-v4.1-flash-free','deepseek-v4.1-flash-1214','DeepSeek-V4.1-Flash']:
            self.assertEqual(c.normalize(name),'deepseek-v4.1-flash')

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
            with sqlite3.connect(oc) as db:
                db.execute('create table session_message(session_id,id,time_created,data,type)')
                msg = dict(model=dict(id='deepseek-v4.1-flash-free'),tokens=dict(input=12,output=3,reasoning=4,cache=dict(read=8,write=1)))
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

    def test_gcp_archive(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c,'HOME',Path(tmp)), patch.object(c,'warnings',set()):
            root = Path(tmp)/'Claude-Backup/按项目分类'
            root.mkdir(parents=True)
            db = sqlite3.connect(':memory:')
            db.execute('create table tail(id,app)')
            msg = dict(id='msg1',model='test',usage=dict(input_tokens=1,output_tokens=3,cache_read_input_tokens=5))
            record = dict(timestamp='2026-10-01T14:22:00Z',sessionId='s',type='assistant',message=msg)
            raw = (json.dumps(record)+'\n') * 2
            index = '类别,原始路径,归档相对路径,归档SHA-256\n'
            for name in ('old','new'):
                (root/(name+'.jsonl')).write_text(raw)
                index += f'主会话,.claude/projects/-home-dev-projects-demo/a,{name}.jsonl,{c.hashlib.sha256(raw.encode()).hexdigest()}\n'
            (root/'会话来源索引.csv').write_text(index)
            rows = c.backup_rows(db,[])
            self.assertEqual(rows[0][4:],[1,1,3,5,0,'gcp'])
            self.assertEqual(c.backup_rows(db,[]),rows)
            self.assertEqual(c.backup_rows(db,[c.digest('claude:s:msg1')]),[])
            (root/'old.jsonl').write_text('invalid')
            self.assertEqual(c.backup_rows(db,[]),rows)
            self.assertTrue(c.warnings)

    def test_remote_snapshot(self):
        import import_gcp
        with tempfile.TemporaryDirectory() as tmp, patch.object(c,'HOME',Path(tmp)):
            db = sqlite3.connect(':memory:')
            db.execute('create table tail(id,app)')
            db.execute('create table gcp_cache(id integer primary key,signature,data)')
            key = c.digest('claude:s:m')
            row = [1700000000,c.digest('s'),'foo',2,3,4,5]
            db.execute('insert into gcp_cache values(1,?,?)',('old',json.dumps({key:row})))
            data = {'events':{key:row+['claude'],c.digest('agy:s:1'):row+['agy']}}
            with patch.object(c,'warnings',set()), redirect_stdout(StringIO()):
                for _ in range(2):
                    import_gcp.merge(db,data)
                    rows=c.backup_rows(db,[])
                    self.assertEqual({r[1] for r in rows},{'agy','claude'})
                    self.assertEqual(sum(r[4] for r in rows),2)
                    self.assertEqual(len(c.backup_rows(db,[key])),1)

    def test_prices(self):
        rates=c.reference_prices({})
        self.assertEqual(rates['smart'],rates['smart:high'])
        self.assertEqual(rates['router'],[3,15,.3,3.75])
        self.assertEqual(rates['gpt-reserve'][:3],[.2,1.2,.02])
        self.assertEqual(rates['big-pickle'],[1.32,3.96,.044,0])
        self.assertEqual(rates['codex-auto-review'],[.2,1.2,.02,.25])

    def test_muse_tiers(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c,'OC',Path(tmp)/'oc.db'):
            with sqlite3.connect(c.OC) as db:
                db.execute("create table session_message(time_created,session_id,data,type)")
                for read in (199999,200000):
                    data=dict(model=dict(id='meta/muse-ember:free'),tokens=dict(input=1,output=2,cache=dict(read=read)))
                    db.execute("insert into session_message values(1700000000000,'s',?,'assistant')",(json.dumps(data),))
            day=c.dt.datetime.fromtimestamp(1700000000).date().isoformat()
            rows=c.muse_tiers([[day,'opencode','muse-ember','',2,2,4,399999,0]])
            self.assertEqual([(r[7],r[10]) for r in rows],[(199999,False),(200000,True)])

    def test_aliases(self):
        base=[1,2,3,4]
        prices={m:base for m in ('claude-opus-4-6','gpt-5.5','gemini-4-hydrogen','gemini-4-argon')}
        names=['claude-opus-4.6-thinking','claude-opus-4-6-thinking','gpt-5.5-2026-04-23',
               'gemini-4-hydrogen-tiered-high','orchestrator-argon']
        rates,aliases=c.resolve_prices(names+['unknown','gpt-5.5-unlisted','iceman'],prices)
        self.assertEqual(set(rates),set(names))
        for name in names:
            self.assertEqual(rates[name],prices[aliases[name]])
        prices[names[0]]=[2,4,6,8]
        rates,aliases=c.resolve_prices(names,prices)
        self.assertEqual(rates[names[0]],prices[names[0]])
        self.assertNotIn(names[0],aliases)

    def test_reference_channels(self):
        rates,_=c.resolve_prices(['glm-5.2-maas','k-exaone_v2.5','beam','flint-40b'],{'beam':[0]*4})
        self.assertEqual(rates['glm-5.2-maas'][2],.14)
        self.assertEqual(rates['k-exaone_v2.5'][:2],[.12,.62])
        self.assertGreater(rates['beam'][0],0)
        self.assertNotIn('flint-40b',rates)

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
