"""Tiny SQLite wrapper. One connection, one lock: plenty for a local tracker."""
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS trackers(
  id TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  recipient TEXT NOT NULL,
  created_at REAL NOT NULL,
  nudge_after_h REAL,
  nudged INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0,
  base_url TEXT
);
CREATE TABLE IF NOT EXISTS links(
  id TEXT PRIMARY KEY,
  tracker_id TEXT NOT NULL REFERENCES trackers(id),
  url TEXT NOT NULL,
  fallback_url TEXT,
  expires_at REAL,
  max_clicks INTEGER,
  revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY,
  tracker_id TEXT NOT NULL,
  link_id TEXT,
  kind TEXT NOT NULL,
  ts REAL NOT NULL,
  ip_hash TEXT,
  ua TEXT,
  client TEXT,
  device TEXT,
  verdict TEXT NOT NULL,
  confidence REAL,
  dwell_ms INTEGER,
  fingerprint TEXT,
  ordinal INTEGER
);
CREATE INDEX IF NOT EXISTS ev_tracker ON events(tracker_id, ts);
CREATE INDEX IF NOT EXISTS ev_link ON events(link_id);
CREATE INDEX IF NOT EXISTS tr_created ON trackers(created_at);
"""


class DB:
    def __init__(self, path):
        self._lock = threading.RLock()
        self._c = sqlite3.connect(str(path), check_same_thread=False, timeout=5)
        self._c.row_factory = sqlite3.Row
        with self._lock:
            self._c.execute("PRAGMA journal_mode=WAL")
            self._c.executescript(SCHEMA)

    def q(self, sql, args=()):
        with self._lock:
            return [dict(r) for r in self._c.execute(sql, args).fetchall()]

    def q1(self, sql, args=()):
        with self._lock:
            row = self._c.execute(sql, args).fetchone()
            return dict(row) if row else None

    def w(self, sql, args=()):
        with self._lock:
            cur = self._c.execute(sql, args)
            self._c.commit()
            return cur.lastrowid

    def close(self):
        with self._lock:
            self._c.close()
