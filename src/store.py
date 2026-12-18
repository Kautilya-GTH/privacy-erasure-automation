"""SQLite stand-ins: the request-tracking app, two external systems, plans and the audit log."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
-- Request-tracking app: one row per erasure request.
CREATE TABLE IF NOT EXISTS requests (
    request_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, due_date TEXT NOT NULL,
    email_body TEXT NOT NULL, emails_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN
        ('New', 'Awaiting approval', 'Needs attention', 'Done')),
    operator TEXT, completed_at TEXT, summary_json TEXT);
-- Sales-engagement tool (prospects that receive sequences).
CREATE TABLE IF NOT EXISTS prospects (
    prospect_id TEXT PRIMARY KEY, email TEXT NOT NULL, name TEXT, sequence TEXT);
-- Call-recording tool.
CREATE TABLE IF NOT EXISTS recordings (
    call_id TEXT PRIMARY KEY, title TEXT, conversation_type TEXT NOT NULL,
    participants_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT NOT NULL, created_at TEXT NOT NULL,
    plan_json TEXT NOT NULL, plan_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending_approval', 'executed', 'superseded')));
-- Append-only audit trail of every search, decision, approval, deletion and check.
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, request_id TEXT NOT NULL,
    actor TEXT NOT NULL, event TEXT NOT NULL, system TEXT, record_id TEXT, detail TEXT);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
"""


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript(SCHEMA)
    return conn


def seed(conn: sqlite3.Connection, fixture: Path) -> list[dict]:
    """Load the synthetic systems. Returns the inbound request emails (not yet logged)."""
    data = json.loads(Path(fixture).read_text(encoding="utf-8"))
    conn.execute("DELETE FROM prospects")
    conn.execute("DELETE FROM recordings")
    conn.executemany("INSERT INTO prospects VALUES (?, ?, ?, ?)",
                     [(p["prospect_id"], p["email"], p["name"], p["sequence"])
                      for p in data["sales_engagement"]])
    conn.executemany("INSERT INTO recordings VALUES (?, ?, ?, ?)",
                     [(r["call_id"], r["title"], r["conversation_type"],
                       json.dumps(r["participants"])) for r in data["call_recordings"]])
    conn.commit()
    return data["requests"]


def audit(conn: sqlite3.Connection, at: str, request_id: str, actor: str, event: str,
          system: str | None = None, record_id: str | None = None, detail: str = "") -> None:
    conn.execute("INSERT INTO audit_log (at, request_id, actor, event, system, record_id, detail) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (at, request_id, actor, event, system, record_id, detail))
