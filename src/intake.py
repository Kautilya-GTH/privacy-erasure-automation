"""Intake: log the request in the tracking app and pull out the email addresses."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, timedelta

from src.store import audit

RESPONSE_DAYS = 30            # PLACEHOLDER: set to the deadline your regulation and policy require
INTERNAL_DOMAINS = ("vendor.example",)   # PLACEHOLDER: your own staff domains, never erased here

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def extract_emails(text: str, internal_domains: tuple[str, ...] = INTERNAL_DOMAINS) -> list[str]:
    """Lower-cased, de-duplicated addresses in order of appearance, minus staff domains."""
    seen: list[str] = []
    for match in _EMAIL.findall(text):
        email = match.lower().rstrip(".")
        if email.split("@", 1)[1] in internal_domains or email in seen:
            continue
        seen.append(email)
    return seen


def log_request(conn: sqlite3.Connection, request_id: str, received_at: str, email_body: str,
                *, actor: str = "automation") -> list[str]:
    """Create the tracking record (status New) with its due date. Idempotent per request_id."""
    if conn.execute("SELECT 1 FROM requests WHERE request_id = ?", (request_id,)).fetchone():
        return json.loads(conn.execute("SELECT emails_json FROM requests WHERE request_id = ?",
                                       (request_id,)).fetchone()[0])
    emails = extract_emails(email_body)
    due = (date.fromisoformat(received_at) + timedelta(days=RESPONSE_DAYS)).isoformat()
    conn.execute("INSERT INTO requests (request_id, received_at, due_date, email_body, "
                 "emails_json, status) VALUES (?, ?, ?, ?, ?, 'New')",
                 (request_id, received_at, due, email_body, json.dumps(emails)))
    audit(conn, received_at, request_id, actor, "request_logged",
          detail=f"{len(emails)} address(es); due {due}")
    conn.commit()
    return emails
