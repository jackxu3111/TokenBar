"""Exchange two existing TokenBar device snapshots through a paired Orca terminal.

Run with Python -IB. The Mac schedules this file; the Windows copy answers only
inside a dedicated terminal. No listener, network client, credentials or log scan.
"""
import base64
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import zlib

HERE = Path(__file__).resolve().parent
WINDOWS = sys.platform == 'win32'
if __name__ == '__main__':
    resources = (Path(os.environ['LOCALAPPDATA']) / 'Programs/TokenBar/runtime' if WINDOWS
                 else Path.home() / 'Applications/TokenBar.app/Contents/Resources')
    sys.path.insert(0, str(resources))

import remote
import collect

BLOCK = 512
PAGE = 12000
LIMIT = remote.MAX_SNAPSHOT_BYTES
TIMEOUT = 180
WINDOWS_COMMAND = (r'& "$env:LOCALAPPDATA\Programs\TokenBar\runtime\python.exe" '
                   r'-IB "$env:LOCALAPPDATA\TokenBar\OrcaSync\orca_sync.py"')


class SyncError(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise SyncError(reason)


def encode(obj):
    return json.dumps(obj, separators=(',', ':'), sort_keys=True).encode('ascii')


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def pack(obj):
    raw = encode(obj)
    require(len(raw) <= LIMIT, 'size_limit')
    return base64.b64encode(zlib.compress(raw)).decode('ascii')


def unpack(data):
    require(len(data) <= LIMIT * 2, 'size_limit')
    decoder = zlib.decompressobj()
    raw = decoder.decompress(base64.b64decode(data, validate=True), LIMIT + 1)
    require(len(raw) <= LIMIT and decoder.eof and not decoder.unused_data, 'invalid_packet')
    return json.loads(raw)


def blocks(rows):
    # Keep dated rollups first and recent records last. One appended row should
    # normally invalidate only the last block, even when SQLite changes row order.
    ordered = sorted(rows, key=lambda r: (isinstance(r[0], int), r))
    return [ordered[i:i + BLOCK] for i in range(0, len(ordered), BLOCK)]


def manifest(parts):
    return [digest(part) for part in parts]


def delta(snapshot, known):
    parts = blocks(snapshot['rows'])
    hashes = manifest(parts)
    changed = [None if i < len(known) and h == known[i] else parts[i]
               for i, h in enumerate(hashes)]
    return dict(device=snapshot['device_id'], stamp=snapshot['generated_at_ns'],
                records=snapshot['records'], parts=changed, checksum=digest(hashes))


def restore(patch, cached, peer):
    require(patch['device'] == peer, 'wrong_device')
    parts = patch['parts']
    require(isinstance(parts, list) and 0 < len(parts) <= (remote.MAX_EVENTS + BLOCK - 1) // BLOCK,
            'invalid_block_count')
    result = []
    for i, part in enumerate(parts):
        if part is None:
            require(i < len(cached), 'missing_block')
            part = cached[i]
        require(isinstance(part, list) and 0 < len(part) <= BLOCK, 'invalid_block')
        result.append(part)
    require(digest(manifest(result)) == patch['checksum'], 'checksum_mismatch')
    rows = [r for part in result for r in part]
    require(len(rows) == patch['records'] and len(encode(rows)) <= LIMIT, 'invalid_size')
    remote._validate_device_rows(rows)
    return dict(schema=remote.DEVICE_SCHEMA, device_id=peer, generated_at_ns=patch['stamp'],
                complete=True, records=len(rows), rows=rows)


def peer_cache(db, config):
    own = db.execute("select value from meta where key='device_id'").fetchone()
    require(own == (config['device'],) and config['peer'] != config['device'], 'wrong_device')
    row = db.execute("""select d.source_id,d.data from remote_device_snapshots d
                        join remote_sources s on s.id=d.source_id
                        where d.device_id=? and s.enabled=1 and s.kind='snapshot'""",
                     (config['peer'],)).fetchone()
    require(row is not None, 'peer_disabled_or_missing')
    return row[0], blocks(json.loads(row[1]))


def apply(db, config, source, cached, patch):
    snap = restore(patch, cached, config['peer'])
    # The source ID is mandatory. Never recreate a removed source or import
    # into a different machine's slot. Older generations are refused by remote.
    if len(patch['parts']) != len(cached) or any(part is not None for part in patch['parts']):
        remote.import_snapshot(db, snap, source_id=source)
    return sum(sum(row[5:9]) for row in snap['rows'])


def write_status(state, **details):
    path = HERE / 'status.json'
    tmp = path.with_suffix('.tmp')
    tmp.write_bytes(encode(dict(state=state, updated_at=int(time.time()), **details)))
    tmp.replace(path)


class Console:
    """No console echo or PowerShell history for incoming data."""
    def __init__(self):
        import ctypes
        self.api = ctypes.windll.kernel32
        self.handle = self.api.GetStdHandle(-10)
        self.mode = ctypes.c_uint()
        require(self.api.GetConsoleMode(self.handle, ctypes.byref(self.mode)), 'console_required')
        require(self.api.SetConsoleMode(self.handle, self.mode.value & ~6), 'console_mode')

    def close(self):
        self.api.SetConsoleMode(self.handle, self.mode.value)

    def read(self):
        import ctypes
        buf = ctypes.create_unicode_buffer(8192)
        count = ctypes.c_uint()
        chunks = []
        length = 0
        while True:
            require(self.api.ReadConsoleW(self.handle, buf, len(buf), ctypes.byref(count), None)
                    and count.value, 'console_closed')
            chunk = buf[:count.value]
            length += len(chunk)
            require(length <= PAGE + 1, 'page_too_large')
            chunks.append(chunk)
            if chunk.endswith('!'):
                return ''.join(chunks)[:-1]

    def send(self, obj):
        data = pack(obj)
        for i in range(0, len(data), PAGE):
            part = data[i:i + PAGE]
            for j in range(0, len(part), 60):
                print('TB.DATA.' + part[j:j + 60])
            if i + PAGE < len(data):
                print('TB.MORE', flush=True)
                require(self.read() == 'NEXT', 'bad_ack')
        print('TB.END', flush=True)

    def receive(self):
        chunks = []
        while True:
            page = self.read()
            require(page and page[0] in 'MF', 'invalid_page')
            chunks.append(page[1:])
            require(len(chunks) * PAGE <= LIMIT * 2, 'size_limit')
            if page[0] == 'F':
                return unpack(''.join(chunks))
            print('TB.ACK', flush=True)


class Terminal:
    def __init__(self, config):
        self.cli = config['orca']
        self.env = config['environment']
        self.tree = config['worktree']
        self.cursor = '0'
        self.deadline = time.monotonic() + TIMEOUT

    def call(self, action, *args):
        cmd = [self.cli, 'terminal', action, '--environment', self.env, '--json']
        if action != 'create':
            cmd.extend(['--terminal', self.handle])
        reply = subprocess.run([*cmd, *args], capture_output=True, timeout=20)
        require(reply.returncode == 0, 'orca_' + action)
        body = json.loads(reply.stdout)
        require(body['ok'], 'orca_' + action)
        return body['result']

    @contextmanager
    def open(self):
        result = self.call('create', '--worktree', self.tree, '--shell', 'powershell.exe',
                           '--title', 'TokenBar Sync', '--command', WINDOWS_COMMAND)
        self.handle = result['terminal']['handle']
        try:
            require(result['terminal']['worktreeId'] == self.tree.removeprefix('id:'), 'wrong_workspace')
            yield self
        finally:
            self.call('close')

    def read_page(self):
        data = []
        while time.monotonic() < self.deadline:
            terminal = self.call('read', '--cursor', self.cursor, '--limit', '500')['terminal']
            require(not terminal.get('truncated'), 'truncated')
            self.cursor = terminal['nextCursor']
            for line in terminal['tail']:
                if line.startswith('TB.ERROR'):
                    raise SyncError('peer_error')
                if line in ('TB.MORE', 'TB.END', 'TB.ACK'):
                    return line, ''.join(data)
                if line.startswith('TB.DATA.'):
                    data.append(line[8:])
            if not terminal['limited']:
                time.sleep(.15)
        raise SyncError('timeout')

    def receive(self):
        chunks = []
        while True:
            marker, part = self.read_page()
            require(marker in ('TB.MORE', 'TB.END') and 0 < len(part) <= PAGE, 'invalid_page')
            chunks.append(part)
            require(len(chunks) * PAGE <= LIMIT * 2, 'size_limit')
            if marker == 'TB.END':
                return unpack(''.join(chunks))
            self.call('send', '--text', 'NEXT!')

    def send(self, obj):
        data = pack(obj)
        for i in range(0, len(data), PAGE):
            more = i + PAGE < len(data)
            self.call('send', '--text', ('M' if more else 'F') + data[i:i + PAGE] + '!')
            if more:
                require(self.read_page() == ('TB.ACK', ''), 'bad_ack')


def exchange(db, config, channel, responder):
    source, cached = peer_cache(db, config)
    local = remote.export_local(db)
    hello = dict(device=config['device'], peer=config['peer'], known=manifest(cached))
    if responder:
        channel.send(hello)
    other = channel.receive()
    require(other['device'] == config['peer'] and other['peer'] == config['device'], 'wrong_peer')
    outgoing = delta(local, other['known'])
    if not responder:
        channel.send(dict(hello, patch=outgoing))
        other = channel.receive()
        require(other['ack'] == outgoing['checksum'], 'missing_confirmation')
    incoming = other['patch']
    peer_total = apply(db, config, source, cached, incoming)
    local_total = sum(sum(r[5:9]) for r in local['rows'])
    stats = dict(local_tokens=local_total, peer_tokens=peer_total,
                 blocks_sent=sum(p is not None for p in outgoing['parts']),
                 blocks_received=sum(p is not None for p in incoming['parts']))
    if responder:
        write_status('ok', **stats)
        channel.send(dict(ack=incoming['checksum'], patch=outgoing))
    return stats


def main():
    os.umask(0o077)
    timer = threading.Timer(TIMEOUT + 30, lambda: os._exit(2))
    timer.daemon = True
    timer.start()
    try:
        config = json.loads((HERE / 'config.json').read_bytes())
        path = collect.ROOT / 'usage.sqlite'
        with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=10)) as db:
            db.execute('pragma foreign_keys=on')
            if WINDOWS:
                with closing(Console()) as channel:
                    exchange(db, config, channel, True)
            else:
                with Terminal(config).open() as channel:
                    stats = exchange(db, config, channel, False)
                write_status('ok', **stats)
        return 0
    except Exception as exc:
        reason = str(exc) if isinstance(exc, SyncError) else type(exc).__name__
        write_status('retry', reason=reason)
        if WINDOWS:
            print('TB.ERROR', flush=True)
        return 1
    finally:
        timer.cancel()


if __name__ == '__main__':
    raise SystemExit(main())
