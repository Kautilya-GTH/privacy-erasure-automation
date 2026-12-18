"""Adapters for the two external systems. Real ones would call the vendors' APIs.

Each adapter exposes the same two operations the engine needs: search by email and
delete one record. The engine never touches the tables directly.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Record:
    system: str
    record_id: str
    email: str
    label: str
    customer_conversation: bool = False


class SystemAdapter(Protocol):
    name: str

    def search(self, email: str) -> list[Record]: ...
    def delete(self, record_id: str) -> bool: ...


class SalesEngagement:
    """Stand-in for a sales-engagement tool (e.g. Outreach): prospects in sequences."""

    name = "sales_engagement"

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def search(self, email: str) -> list[Record]:
        rows = self._conn.execute("SELECT prospect_id, email, sequence FROM prospects "
                                  "WHERE lower(email) = ? ORDER BY prospect_id", (email,))
        return [Record(self.name, pid, mail.lower(), f"prospect in '{seq}'")
                for pid, mail, seq in rows]

    def delete(self, record_id: str) -> bool:
        return self._conn.execute("DELETE FROM prospects WHERE prospect_id = ?",
                                  (record_id,)).rowcount == 1


class CallRecordings:
    """Stand-in for a call-recording tool (e.g. Gong): recordings with participants."""

    name = "call_recordings"

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def search(self, email: str) -> list[Record]:
        out = []
        for call_id, title, ctype, parts in self._conn.execute(
                "SELECT call_id, title, conversation_type, participants_json FROM recordings "
                "ORDER BY call_id"):
            if email in (p.lower() for p in json.loads(parts)):
                out.append(Record(self.name, call_id, email, f"recording '{title}' ({ctype})",
                                  customer_conversation=(ctype == "customer")))
        return out

    def delete(self, record_id: str) -> bool:
        return self._conn.execute("DELETE FROM recordings WHERE call_id = ?",
                                  (record_id,)).rowcount == 1


def default_adapters(conn: sqlite3.Connection) -> list[SystemAdapter]:
    return [SalesEngagement(conn), CallRecordings(conn)]
