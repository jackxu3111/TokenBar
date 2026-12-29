"""Merge a complete, anonymous GCP usage export into the local cache."""
import json
import os
import re
import sqlite3
import sys
import collect


def merge(db, data):
    events = data['events']
    if not events:
        raise ValueError('No usage records in export')
    rows = []
    for key,(t,sid,model,i,o,r,w,app) in events.items():
        if (app not in ('claude','agy') or not re.fullmatch('[0-9a-f]{16}',key)
                or not re.fullmatch('[0-9a-f]{16}',sid)
                or not re.fullmatch(r'[\w./:@+\-]{1,140}',model)
                or not all(type(n) is int and 0 <= n < 2**50 for n in (i,o,r,w))
                or not isinstance(t,int) or not 0 < t < 4102444800):
            raise ValueError('Invalid usage metadata')
        rows.append((key,t,sid,collect.normalize(model),i,o,r,w,app))
    with db:
        collect.create_remote_table(db)
        db.executemany("""insert into gcp_remote values(?,?,?,?,?,?,?,?,?)
            on conflict(id) do update set t=excluded.t, model=excluded.model, i=excluded.i, o=excluded.o,
            r=excluded.r, w=excluded.w
            where excluded.t>=gcp_remote.t and gcp_remote.sid=excluded.sid and gcp_remote.app=excluded.app""",rows)
        print('GCP usage records:', db.execute('select count(*) from gcp_remote').fetchone()[0])


if __name__ == '__main__':
    os.umask(0o077)
    data = json.load(sys.stdin)
    collect.ROOT.mkdir(parents=True,exist_ok=True)
    merge(sqlite3.connect(collect.ROOT/'usage.sqlite',timeout=15),data)
