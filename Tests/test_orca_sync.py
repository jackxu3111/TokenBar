import copy
import sqlite3
import unittest
from unittest.mock import Mock, patch

import collect
import remote
import orca_sync as sync


class OrcaSyncTests(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        collect.ensure_remote_schema(db)
        self.config = {'device': 'a' * 32, 'peer': 'b' * 32}
        with db:
            db.execute("insert into meta values('device_id',?)", (self.config['device'],))
        self.rows = [[1700000000 + i, 'codex', 'm', '', 1, i, 0, 0, 0]
                     for i in range(sync.BLOCK + 1)]
        self.rows.append(['2023-01-01', 'claude', 'm', '', 4, 23000000000, 0, 0, 0])
        result = remote.import_snapshot(db, self.snapshot(10), name='peer')
        self.source = result['source']['id']
        _, self.cache = sync.peer_cache(db, self.config)
        self.known = sync.manifest(self.cache)

    def snapshot(self, timestamp):
        return dict(device_id=self.config['peer'], generated_at_ns=timestamp, rows=self.rows,
                    records=len(self.rows), schema=remote.DEVICE_SCHEMA, complete=True)

    def apply(self, change):
        return sync.apply(self.db, self.config, self.source, self.cache, change)

    def test_append_repeat_and_shrink(self):
        self.rows.append([1800000000, 'codex', 'm', '', 1, 50, 5, 0, 0])
        change = sync.delta(self.snapshot(11), self.known)
        self.assertIsNone(change['parts'][0])
        self.assertEqual(len(change['parts'][1]), 3)
        self.assertEqual(self.apply(sync.unpack(sync.pack(change))), sum(r[5] + r[6] for r in self.rows))
        _, self.cache = sync.peer_cache(self.db, self.config)
        self.rows.reverse()
        repeat = sync.delta(self.snapshot(12), sync.manifest(self.cache))
        self.assertEqual(repeat['parts'], [None, None])
        writes = self.db.total_changes
        self.apply(repeat)
        self.assertEqual(self.db.total_changes, writes)
        self.rows = self.cache[0]
        self.apply(sync.delta(self.snapshot(13), sync.manifest(self.cache)))
        self.assertEqual(sync.peer_cache(self.db, self.config)[1], [self.rows])

    def test_reject_corrupt_wrong_peer_stale_and_disabled(self):
        self.rows[-1][5] += 20
        change = sync.delta(self.snapshot(11), self.known)
        corrupt = copy.deepcopy(change)
        corrupt['parts'][0][0][5] += 1
        for bad in (corrupt, dict(change, device='c' * 32), dict(change, records=2),
                    dict(change, stamp=9)):
            with self.assertRaises((sync.SyncError, remote.RemoteError)):
                self.apply(bad)
        self.assertEqual(sync.peer_cache(self.db, self.config)[1], self.cache)
        with self.db:
            self.db.execute('update remote_sources set enabled=0')
        with self.assertRaises(sync.SyncError):
            sync.peer_cache(self.db, self.config)

    def test_interruption_closes_only_owned_terminal(self):
        terminal = sync.Terminal(dict(orca='orca', worktree='id:tree', environment='win'))
        created = {'terminal': {'handle': 'ours', 'worktreeId': 'tree'}}
        with patch.object(terminal, 'call', side_effect=[created, OSError('offline'), {}]) as call:
            with self.assertRaises(OSError), terminal.open():
                terminal.receive()
        self.assertEqual(terminal.handle, 'ours')
        self.assertEqual([c.args[0] for c in call.call_args_list], ['create', 'read', 'close'])
        self.assertEqual(sync.peer_cache(self.db, self.config)[1], self.cache)

    @patch.object(sync, 'write_status')
    def test_recover_after_peer_committed_but_reply_was_lost(self, status):
        peer_db = sqlite3.connect(':memory:')
        self.addCleanup(peer_db.close)
        collect.ensure_remote_schema(peer_db)
        peer_config = dict(device=self.config['peer'], peer=self.config['device'])
        for db, config in [(self.db, self.config), (peer_db, peer_config)]:
            db.executescript('create table baseline(id primary key,data);'
                             'create table tail(t,app,model,sid,i,o,r,w);')
            with db:
                db.execute("insert or ignore into meta values('device_id',?)", (config['device'],))
                db.execute("insert into tail values(1710000000,'codex','m','',10,1,0,0)")
        remote.import_snapshot(peer_db, remote.export_local(self.db), name='Mac')
        with self.db:
            self.db.execute('update tail set i=20')

        def run(drop_reply):
            mac, win = Mock(), Mock()
            _, known = sync.peer_cache(peer_db, peer_config)
            hello = dict(peer_config, known=sync.manifest(known))

            def answer(request):
                win.receive.return_value = request
                sync.exchange(peer_db, peer_config, win, responder=True)
                self.assertEqual(win.send.call_args_list[0].args[0], hello)
                if drop_reply:
                    raise OSError('connection lost')
                mac.receive.side_effect = [win.send.call_args.args[0]]

            mac.receive.side_effect = [hello]
            mac.send.side_effect = answer
            return sync.exchange(self.db, self.config, mac, responder=False)

        with self.assertRaises(OSError):
            run(True)
        self.assertEqual(sync.peer_cache(self.db, self.config)[1], self.cache)
        stats = run(False)
        self.assertEqual((stats['local_tokens'], stats['peer_tokens']), (21, 11))
        self.assertEqual((stats['blocks_sent'], stats['blocks_received']), (0, 1))
        self.assertEqual(run(False)['blocks_received'], 0)
        self.assertEqual(status.call_count, 3)

    def test_packet_limits_and_multipage(self):
        with patch.object(sync, 'LIMIT', 64):
            with self.assertRaises(sync.SyncError):
                sync.pack('x' * 100)
        packed = sync.pack({'values': list(range(100))})
        with patch.object(sync, 'LIMIT', 170):
            with self.assertRaises(sync.SyncError):
                sync.unpack(packed)
        with patch.object(sync, 'PAGE', 80):
            terminal = sync.Terminal(dict(orca='orca', worktree='id:tree', environment='win'))
            messages = []
            with patch.object(terminal, 'call', side_effect=lambda *args: messages.append(args[-1])), \
                 patch.object(terminal, 'read_page', return_value=('TB.ACK', '')):
                terminal.send(self.rows)
            self.assertGreater(len(messages), 1)
            with patch.object(sync.Console, 'read', side_effect=(s[:-1] for s in messages)), \
                 patch('builtins.print'):
                self.assertEqual(sync.Console.receive(object.__new__(sync.Console)), self.rows)
