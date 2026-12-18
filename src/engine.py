"""Plan, approve, execute, verify, write back.

Deletion can't be undone, so the engine never deletes on its own:

1. `plan()` searches every system, decides delete or keep for each record, stores the
   plan and sets the request to "Awaiting approval". Nothing is deleted (dry run).
2. `approve()` needs a named person. It rebuilds the plan and refuses if anything changed
   since the dry run, deletes exactly what was planned, keeps customer recordings,
   re-searches to verify, and writes the result back to the tracking app.

Every step lands in an append-only audit log.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass

from src.adapters import Record, SystemAdapter, default_adapters
from src.store import audit

AUTOMATION = "automation"


class StalePlanError(RuntimeError):
    """The systems changed between the dry run and the approval."""


class ApprovalError(RuntimeError):
    pass


@dataclass(frozen=True)
class PlanItem:
    system: str
    record_id: str
    email: str
    label: str
    action: str        # delete | keep
    reason: str


@dataclass(frozen=True)
class Plan:
    request_id: str
    items: tuple[PlanItem, ...]

    @property
    def digest(self) -> str:
        payload = json.dumps([asdict(i) for i in self.items], sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()[:16]

    @property
    def deletions(self) -> tuple[PlanItem, ...]:
        return tuple(i for i in self.items if i.action == "delete")


def _decide(rec: Record) -> PlanItem:
    if rec.customer_conversation:
        return PlanItem(rec.system, rec.record_id, rec.email, rec.label, "keep",
                        "customer conversation: retained under the keep rule")
    return PlanItem(rec.system, rec.record_id, rec.email, rec.label, "delete",
                    "personal data of the requester")


def _emails(conn: sqlite3.Connection, request_id: str) -> list[str]:
    row = conn.execute("SELECT emails_json, status FROM requests WHERE request_id = ?",
                       (request_id,)).fetchone()
    if row is None:
        raise KeyError(f"unknown request {request_id!r}")
    if row[1] == "Done":
        raise ApprovalError(f"{request_id} is already done")
    return json.loads(row[0])


def build_plan(conn: sqlite3.Connection, request_id: str,
               adapters: list[SystemAdapter] | None = None) -> Plan:
    items: dict[tuple[str, str], PlanItem] = {}
    for email in _emails(conn, request_id):
        for adapter in adapters or default_adapters(conn):
            for rec in adapter.search(email):
                items.setdefault((rec.system, rec.record_id), _decide(rec))
    return Plan(request_id, tuple(items[k] for k in sorted(items)))


def plan(conn: sqlite3.Connection, request_id: str, *, now: str,
         adapters: list[SystemAdapter] | None = None) -> Plan:
    """Dry run: search, decide, store the plan. Deletes nothing."""
    adapters = adapters or default_adapters(conn)
    emails = _emails(conn, request_id)
    for email in emails:
        for a in adapters:
            audit(conn, now, request_id, AUTOMATION, "search", a.name,
                  detail=f"{email}: {len(a.search(email))} match(es)")
    result = build_plan(conn, request_id, adapters)
    for item in result.items:
        audit(conn, now, request_id, AUTOMATION, f"planned_{item.action}", item.system,
              item.record_id, item.reason)
    conn.execute("UPDATE plans SET status = 'superseded' "
                 "WHERE request_id = ? AND status = 'pending_approval'", (request_id,))
    if not result.deletions:
        summary = {"deleted": {}, "kept": [i.record_id for i in result.items],
                   "note": "no deletable records found"}
        conn.execute("UPDATE requests SET status = 'Done', operator = ?, completed_at = ?, "
                     "summary_json = ? WHERE request_id = ?",
                     (AUTOMATION, now, json.dumps(summary), request_id))
        audit(conn, now, request_id, AUTOMATION, "closed", detail="nothing to delete")
    else:
        conn.execute("INSERT INTO plans (request_id, created_at, plan_json, plan_hash, status) "
                     "VALUES (?, ?, ?, ?, 'pending_approval')",
                     (request_id, now, json.dumps([asdict(i) for i in result.items]),
                      result.digest))
        conn.execute("UPDATE requests SET status = 'Awaiting approval' WHERE request_id = ?",
                     (request_id,))
    conn.commit()
    return result


@dataclass(frozen=True)
class Outcome:
    request_id: str
    deleted: dict[str, int]
    kept: tuple[str, ...]
    status: str


def approve(conn: sqlite3.Connection, request_id: str, *, approver: str, now: str,
            adapters: list[SystemAdapter] | None = None) -> Outcome:
    """Execute an approved plan. Refuses a stale plan or a missing/automated approver."""
    if not approver.strip() or approver == AUTOMATION:
        raise ApprovalError("a named person must approve deletions")
    adapters = adapters or default_adapters(conn)
    row = conn.execute("SELECT id, plan_hash FROM plans WHERE request_id = ? "
                       "AND status = 'pending_approval' ORDER BY id DESC LIMIT 1",
                       (request_id,)).fetchone()
    if row is None:
        raise ApprovalError(f"no plan awaiting approval for {request_id}; run a dry run first")
    plan_id, planned_hash = row
    current = build_plan(conn, request_id, adapters)
    if current.digest != planned_hash:
        audit(conn, now, request_id, approver, "approval_refused", detail="plan is stale")
        conn.commit()
        raise StalePlanError("records changed since the dry run; run the dry run again")
    audit(conn, now, request_id, approver, "approved", detail=f"plan {planned_hash}")

    by_name = {a.name: a for a in adapters}
    deleted: dict[str, int] = {}
    for item in current.items:
        if item.action == "keep":
            audit(conn, now, request_id, AUTOMATION, "kept", item.system, item.record_id,
                  item.reason)
            continue
        if by_name[item.system].delete(item.record_id):
            deleted[item.system] = deleted.get(item.system, 0) + 1
            audit(conn, now, request_id, AUTOMATION, "deleted", item.system, item.record_id)
        else:
            audit(conn, now, request_id, AUTOMATION, "delete_missing", item.system,
                  item.record_id, "record was already gone")

    remaining = build_plan(conn, request_id, adapters).deletions
    status = "Done" if not remaining else "Needs attention"
    audit(conn, now, request_id, AUTOMATION, "verified",
          detail="no deletable records remain" if not remaining
          else f"{len(remaining)} deletable record(s) still found")
    kept = tuple(i.record_id for i in current.items if i.action == "keep")
    summary = {"deleted": deleted, "kept": list(kept), "plan": planned_hash}
    conn.execute("UPDATE requests SET status = ?, operator = ?, completed_at = ?, "
                 "summary_json = ? WHERE request_id = ?",
                 (status, approver, now if status == "Done" else None, json.dumps(summary),
                  request_id))
    conn.execute("UPDATE plans SET status = 'executed' WHERE id = ?", (plan_id,))
    conn.commit()
    return Outcome(request_id, deleted, kept, status)
