import copy
import json
import sqlite3
import unittest

import collect
import remote


class DeviceSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.mac = self.database()
        self.win = self.database()
        self.gcp = {'events': {'one': [1780333200, 's', 'm', 100, 0, 0, 0, 'codex']}}
        remote.import_snapshot(self.mac, self.gcp, name='GCP')
        remote.import_snapshot(self.win, self.gcp, name='GCP')
        history = [['2026-06-01', 'codex', 'm', '', 42, 1, 2, 3, 22000000000]]
        with self.mac:
            self.mac.execute('insert into baseline values(1,?)',
                             (json.dumps([history, {}, {'private-price': 1}, []]),))
            self.mac.execute("insert into tail values(1780333200,'codex','m','',10,20,30,40)")
        with self.win:
            self.win.execute("insert into tail values(1780333200,'claude','m','',2,3,4,5)")

    def database(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        collect.ensure_remote_schema(db)
        db.executescript('create table baseline(id primary key,data);'
                         'create table tail(t,app,model,sid,i,o,r,w);')
        return db

    def combined(self, db):
        remote_rows = collect.remote_rows(db, [], collect.ZoneInfo('UTC'))
        return sum(sum(r[5:9]) for r in remote.export_local(db)['rows'] + remote_rows)

    def test_round_trip_both_directions(self):
        payload = remote.export_local(self.mac)
        self.assertNotIn('private-price', json.dumps(payload))
        self.assertEqual(payload['records'], 2)
        first = remote.import_snapshot(self.win, payload, name='Mac')['source']
        self.assertEqual(first['records'], 2)
        remote.import_snapshot(self.mac, remote.export_local(self.win), name='Windows')
        self.assertEqual(self.combined(self.win), 22000000220)
        self.assertEqual(self.combined(self.mac), self.combined(self.win))
        rows = collect.remote_rows(self.win, [], collect.ZoneInfo('Asia/Shanghai'))
        self.assertEqual(sorted((r[0], r[4]) for r in rows if r[9] == first['id']),
                         [('2026-06-01', 42), ('2026-06-02', 1)])
        self.assertEqual(remote.import_snapshot(self.win, payload)['source']['id'], first['id'])
        self.assertEqual(self.combined(self.win), self.combined(self.mac))
        with self.mac:
            self.mac.execute('update tail set i=11')
        newer = remote.export_local(self.mac)
        newer['generated_at_ns'] = payload['generated_at_ns'] + 1
        remote.import_snapshot(self.win, newer, source_id=first['id'])
        self.assertEqual(self.combined(self.win), 22000000221)
        with self.assertRaises(remote.RemoteError):
            remote.import_snapshot(self.win, payload)
        with self.win:
            self.win.execute('update remote_sources set enabled=0 where id=?', (first['id'],))
        self.assertEqual(self.combined(self.win), 114)
        remote.delete_source(self.win, first['id'])
        self.assertEqual(self.win.execute('select count(*) from remote_device_snapshots').fetchone()[0], 0)

    def test_reject_invalid_and_mixed_snapshots(self):
        raw = remote.export_local(self.mac)
        with self.assertRaises(remote.RemoteError):
            remote.import_snapshot(self.mac, raw)
        sid = remote.import_snapshot(self.win, raw)['source']['id']
        with self.assertRaises(remote.RemoteError):
            remote.import_snapshot(self.win, self.gcp, source_id=sid)
        for invalid in [dict(raw, complete=False), dict(raw, records=7), dict(raw, rows=[]),
                        dict(raw, device_id='wrong'), dict(raw, device_id='f'*32)]:
            with self.assertRaises(remote.RemoteError):
                remote.import_snapshot(self.win, invalid, source_id=sid)
        for idx, value in [(0, '2026-02-30'), (3, '/private/session'), (5, -1), (6, True)]:
            invalid = copy.deepcopy(raw)
            invalid['rows'][0][idx] = value
            with self.assertRaises(remote.RemoteError):
                remote.import_snapshot(self.win, invalid)
        self.assertEqual(self.combined(self.win), 22000000220)
