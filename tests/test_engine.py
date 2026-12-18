import sqlite3

import pytest

from src import engine
from src.adapters import CallRecordings, SalesEngagement


def counts(conn):
    return (conn.execute("SELECT COUNT(*) FROM prospects").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM recordings").fetchone()[0])


def test_dry_run_deletes_nothing_and_waits_for_approval(conn):
    before = counts(conn)
    plan = engine.plan(conn, "RTBF-0001", now="2026-03-03")
    assert counts(conn) == before
    assert {(i.record_id, i.action) for i in plan.items} == {
        ("P-100", "delete"), ("P-101", "delete"), ("REC-9001", "delete"), ("REC-9002", "keep")}
    status = conn.execute("SELECT status FROM requests WHERE request_id='RTBF-0001'").fetchone()
    assert status == ("Awaiting approval",)


def test_customer_recordings_are_kept(conn):
    engine.plan(conn, "RTBF-0001", now="2026-03-03")
    out = engine.approve(conn, "RTBF-0001", approver="A. Operator", now="2026-03-04")
    assert out.deleted == {"sales_engagement": 2, "call_recordings": 1}
    assert out.kept == ("REC-9002",)
    remaining = {r for (r,) in conn.execute("SELECT call_id FROM recordings")}
    assert remaining == {"REC-9002", "REC-9003", "REC-9004"}
    assert conn.execute("SELECT prospect_id FROM prospects ORDER BY 1").fetchall() == [
        ("P-200",), ("P-300",)]                     # other people untouched


@pytest.mark.parametrize("approver", ["", "  ", "automation"])
def test_needs_a_named_person(conn, approver):
    engine.plan(conn, "RTBF-0002", now="2026-03-06")
    with pytest.raises(engine.ApprovalError, match="named person"):
        engine.approve(conn, "RTBF-0002", approver=approver, now="2026-03-06")


def test_approval_without_dry_run_is_refused(conn):
    with pytest.raises(engine.ApprovalError, match="dry run"):
        engine.approve(conn, "RTBF-0002", approver="A. Operator", now="2026-03-06")


def test_stale_plan_is_refused(conn):
    engine.plan(conn, "RTBF-0002", now="2026-03-06")
    conn.execute("INSERT INTO prospects VALUES ('P-999', 'omar.r@example.net', 'Omar', 'New')")
    with pytest.raises(engine.StalePlanError):
        engine.approve(conn, "RTBF-0002", approver="A. Operator", now="2026-03-07")
    assert counts(conn)[0] == 5                      # nothing deleted
    engine.plan(conn, "RTBF-0002", now="2026-03-07")
    out = engine.approve(conn, "RTBF-0002", approver="A. Operator", now="2026-03-07")
    assert out.deleted == {"sales_engagement": 2, "call_recordings": 1} and out.status == "Done"


def test_nothing_found_closes_without_approval(conn):
    plan = engine.plan(conn, "RTBF-0003", now="2026-03-03")
    assert plan.items == ()
    status, operator = conn.execute("SELECT status, operator FROM requests "
                                    "WHERE request_id='RTBF-0003'").fetchone()
    assert (status, operator) == ("Done", "automation")


def test_done_requests_cannot_be_rerun(conn):
    engine.plan(conn, "RTBF-0002", now="2026-03-06")
    engine.approve(conn, "RTBF-0002", approver="A. Operator", now="2026-03-06")
    with pytest.raises(engine.ApprovalError, match="already done"):
        engine.plan(conn, "RTBF-0002", now="2026-03-07")


def test_write_back_and_needs_attention_when_delete_fails(conn):
    class Stubborn(SalesEngagement):
        def delete(self, record_id):
            return False                                  # pretend the API silently failed
    adapters = [Stubborn(conn), CallRecordings(conn)]
    engine.plan(conn, "RTBF-0002", now="2026-03-06", adapters=adapters)
    out = engine.approve(conn, "RTBF-0002", approver="A. Operator", now="2026-03-06",
                         adapters=adapters)
    assert out.status == "Needs attention"
    row = conn.execute("SELECT status, completed_at FROM requests WHERE request_id='RTBF-0002'"
                       ).fetchone()
    assert row == ("Needs attention", None)


def test_audit_trail_is_complete_and_append_only(conn):
    engine.plan(conn, "RTBF-0001", now="2026-03-03")
    engine.approve(conn, "RTBF-0001", approver="A. Operator", now="2026-03-04")
    events = [e for (e,) in conn.execute(
        "SELECT event FROM audit_log WHERE request_id='RTBF-0001' ORDER BY id")]
    for expected in ("request_logged", "search", "planned_delete", "planned_keep", "approved",
                     "deleted", "kept", "verified"):
        assert expected in events
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM audit_log")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE audit_log SET actor = 'x'")
