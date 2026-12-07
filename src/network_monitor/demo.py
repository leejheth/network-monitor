"""Create synthetic history in a temporary database, never the real one."""
import time
from .db import Store


def seed(cfg, now=None):
    now = int(time.time()) if now is None else now
    start = now - cfg.retention
    store = Store(cfg)
    store.initialize()
    definitions = [
        ('Home Router', 'Network gateway', 1, [(0,48)]),
        ('My iPhone', 'Apple', 104, [(0,10),(13,25),(30,37),(44,48)]),
        ('MacBook Pro', 'Apple', 108, [(4,10),(20,23),(32,36),(46,48)]),
        ('Samsung TV', 'Samsung', 115, [(1,6),(24,27),(42,48)]),
        ("Friend's iPhone", 'Apple', 120, [(16,21.5),(27,30)]),
        ('Windows PC', 'Unknown', 125, [(6,10),(26,31)]),
    ]
    gap = (start+38*3600, start+39*3600)
    import json
    names = {}
    with store.connect() as conn:
        for name, vendor, suffix, spans in definitions:
            mac = f'02:00:00:00:00:{suffix:02x}'
            names[mac] = name
            split = []
            for a,b in spans:
                a,b = int(start+a*3600),int(start+b*3600)
                if a < gap[0] < b:
                    split.append((a,gap[0]-30))
                    if b >= gap[1]: split.append((gap[1],b))
                else:
                    split.append((a,b))
            conn.execute('INSERT INTO devices VALUES (?,?,?,?)', (mac,f'192.168.1.{suffix}',vendor,split[-1][1]))
            conn.executemany('INSERT INTO sessions(mac,started,last_seen,ended) VALUES (?,?,?,?)',
                             [(mac,a,b,None if b==now else b) for a,b in split])
        conn.executemany('INSERT INTO scans VALUES (?,?,?,?)',
                         [(ts,0 if gap[0]<=ts<gap[1] else 1,0 if gap[0]<=ts<gap[1] else 4,
                           'Synthetic outage' if gap[0]<=ts<gap[1] else None) for ts in range(start,now+1,30)])
    cfg.names.write_text(json.dumps(names),encoding='utf-8')
    return store
