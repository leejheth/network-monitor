"""SQLite persistence. UTC Unix seconds, transactional scans, bounded history."""
import json
import logging
import sqlite3
import time
from contextlib import contextmanager

LOG = logging.getLogger(__name__)
SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
  ts INTEGER PRIMARY KEY, ok INTEGER NOT NULL CHECK(ok IN (0,1)),
  count INTEGER NOT NULL, error TEXT
);
CREATE TABLE IF NOT EXISTS devices (
  mac TEXT PRIMARY KEY, ip TEXT NOT NULL, vendor TEXT NOT NULL,
  last_seen INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  id INTEGER PRIMARY KEY, mac TEXT NOT NULL REFERENCES devices(mac) ON DELETE CASCADE,
  started INTEGER NOT NULL, last_seen INTEGER NOT NULL, ended INTEGER,
  misses INTEGER NOT NULL DEFAULT 0,
  CHECK(started <= last_seen), CHECK(ended IS NULL OR ended >= started)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_session ON sessions(mac) WHERE ended IS NULL;
CREATE INDEX IF NOT EXISTS session_mac_time ON sessions(mac, started);
"""


class Store:
    def __init__(self, cfg):
        self.cfg = cfg

    @contextmanager
    def connect(self, readonly=False):
        if readonly:
            conn = sqlite3.connect(self.cfg.db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        else:
            conn = sqlite3.connect(str(self.cfg.db), timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            if readonly:
                conn.execute("PRAGMA query_only=ON")
            else:
                conn.execute("PRAGMA secure_delete=ON")
            with conn:
                yield conn
        finally:
            conn.close()

    def initialize(self):
        self.cfg.db.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._prune(conn, int(time.time()))

    def _prune(self, conn, now):
        cutoff = now - self.cfg.retention
        conn.execute("DELETE FROM sessions WHERE last_seen < ?", (cutoff,))
        conn.execute("UPDATE sessions SET started=? WHERE started < ?", (cutoff, cutoff))
        conn.execute("DELETE FROM devices WHERE last_seen < ?", (cutoff,))
        conn.execute("DELETE FROM scans WHERE ts < ?", (cutoff,))

    def record(self, ts, detections, error=None):
        """None = unknown scan, never evidence of a device being offline."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            prev = conn.execute("SELECT ts, ok FROM scans ORDER BY ts DESC LIMIT 1").fetchone()
            if prev and ts <= prev['ts']:
                LOG.warning("Clock moved backwards or duplicate scan timestamp; skipping scan")
                return
            # Break continuity over failed scans or outages. End at last confirmed sighting.
            if detections is None or not prev or not prev['ok'] or ts - prev['ts'] > self.cfg.interval + self.cfg.grace:
                conn.execute("UPDATE sessions SET ended=last_seen WHERE ended IS NULL")
            if detections is None:
                conn.execute("INSERT INTO scans VALUES (?,0,0,?)", (ts, error or "Unknown scan error"))
            else:
                unique = {d.mac: d for d in detections}
                conn.execute("INSERT INTO scans VALUES (?,1,?,NULL)", (ts, len(unique)))
                opened = {r['mac']: r for r in conn.execute("SELECT * FROM sessions WHERE ended IS NULL")}
                for mac, d in unique.items():
                    conn.execute("""INSERT INTO devices(mac,ip,vendor,last_seen) VALUES (?,?,?,?)
                        ON CONFLICT(mac) DO UPDATE SET ip=excluded.ip,vendor=excluded.vendor,last_seen=excluded.last_seen""",
                                 (mac, d.ip, d.vendor, ts))
                    if mac in opened:
                        conn.execute("UPDATE sessions SET last_seen=?,misses=0 WHERE id=?", (ts, opened[mac]['id']))
                    else:
                        conn.execute("INSERT INTO sessions(mac,started,last_seen) VALUES (?,?,?)", (mac, ts, ts))
                for mac, row in opened.items():
                    if mac not in unique:
                        misses = row['misses'] + 1
                        end = row['last_seen'] if misses >= self.cfg.misses else None
                        conn.execute("UPDATE sessions SET misses=?,ended=? WHERE id=?", (misses, end, row['id']))
            self._prune(conn, ts)

    def names(self):
        try:
            data = json.loads(self.cfg.names.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            return {str(k).lower(): v.strip()[:80] for k, v in data.items() if isinstance(v, str) and v.strip()}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            LOG.warning("Cannot read device names configuration")
            return {}

    def snapshot(self, now=None):
        now = int(time.time()) if now is None else now
        cutoff = now - self.cfg.retention
        payload = dict(start=cutoff, end=now, timezone=self.cfg.timezone, interval=self.cfg.interval,
                       last_scan=None, scanner="waiting", devices=[], unknown=[[cutoff, now]])
        if not self.cfg.db.exists():
            return payload
        with self.connect(readonly=True) as conn:
            conn.execute("BEGIN")  # consistent view across all queries
            scans = list(conn.execute("SELECT * FROM scans WHERE ts>=? AND ts<=? ORDER BY ts", (cutoff, now)))
            latest = scans[-1] if scans else None
            if latest:
                payload['last_scan'] = latest['ts']
                fresh = now - latest['ts'] <= self.cfg.interval + self.cfg.grace
                payload['scanner'] = ('running' if latest['ok'] else 'failed') if fresh else 'stale'
            if not scans:
                # The scanner may be starting, or the clock may have changed.
                payload['scanner'] = 'waiting'
            rows = list(conn.execute("SELECT * FROM devices WHERE last_seen>=? AND last_seen<=?", (cutoff, now)))
            sessions = list(conn.execute("SELECT * FROM sessions WHERE last_seen>=? AND started<=? ORDER BY started,id", (cutoff, now)))
        # Successful scans establish a nominal observation interval; gaps/failures are unknown.
        known = []
        for i, row in enumerate(scans):
            if not row['ok']:
                continue
            ts = row['ts']
            next_ts = scans[i+1]['ts'] if i+1 < len(scans) else now
            upper = min(now, next_ts if next_ts-ts <= self.cfg.interval+self.cfg.grace else ts+self.cfg.interval)
            if known and ts <= known[-1][1]:
                known[-1][1] = max(known[-1][1], upper)
            else:
                known.append([ts, upper])
        unknown = []
        cursor = cutoff
        for start, end in known:
            if start > cursor:
                unknown.append([cursor, start])
            cursor = max(cursor, end)
        if cursor < now:
            unknown.append([cursor, now])
        payload['unknown'] = unknown
        grouped = {}
        for row in sessions:
            grouped.setdefault(row['mac'], []).append(row)
        names = self.names()
        for row in rows:
            mac = row['mac']
            history = []
            state = 'offline' if payload['scanner'] == 'running' else 'unknown'
            for s in grouped.get(mac, []):
                ongoing = s['ended'] is None and payload['scanner'] == 'running'
                if ongoing:
                    state = 'unconfirmed' if s['misses'] else 'online'
                history.append(dict(start=max(cutoff, s['started']), end=min(now, s['last_seen']),
                                    ongoing=ongoing, clipped=s['started'] <= cutoff))
            name = names.get(mac) or (row['vendor'] if row['vendor'] not in ('Unknown', '(Unknown)', '') else 'Device')
            payload['devices'].append(dict(mac=mac, ip=row['ip'], vendor=row['vendor'], name=name,
                                           last_seen=row['last_seen'], state=state, sessions=history))
        rank = {'online': 0, 'unconfirmed': 1, 'offline': 2, 'unknown': 3}
        payload['devices'].sort(key=lambda d: (rank[d['state']], d['name'].lower(), d['mac']))
        return payload
