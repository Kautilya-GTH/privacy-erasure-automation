"""Command line.

    python -m src.cli seed    --db out/rtbf.sqlite        # synthetic systems + log inbound requests
    python -m src.cli plan    --db out/rtbf.sqlite --request RTBF-0001 [--now 2026-03-03]
    python -m src.cli approve --db out/rtbf.sqlite --request RTBF-0001 --by "A. Operator"
    python -m src.cli status  --db out/rtbf.sqlite [--today 2026-03-20]
    python -m src.cli audit   --db out/rtbf.sqlite --request RTBF-0001
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from src import engine, intake, store

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "systems.json"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="rtbf", description="Right to be Forgotten automation")
    sub = p.add_subparsers(dest="cmd", required=True)
    db_default = Path("out/rtbf.sqlite")
    s = sub.add_parser("seed", help="load synthetic systems and log the inbound requests")
    s.add_argument("--db", type=Path, default=db_default)
    s.add_argument("--fixture", type=Path, default=FIXTURE)
    pl = sub.add_parser("plan", help="dry run: search and decide, delete nothing")
    pl.add_argument("--db", type=Path, default=db_default)
    pl.add_argument("--request", required=True)
    pl.add_argument("--now", default=date.today().isoformat())
    ap = sub.add_parser("approve", help="a named person approves; deletions run")
    ap.add_argument("--db", type=Path, default=db_default)
    ap.add_argument("--request", required=True)
    ap.add_argument("--by", required=True)
    ap.add_argument("--now", default=date.today().isoformat())
    st = sub.add_parser("status", help="requests, due dates and overdue flags")
    st.add_argument("--db", type=Path, default=db_default)
    st.add_argument("--today", type=date.fromisoformat, default=date.today())
    au = sub.add_parser("audit", help="audit trail for a request")
    au.add_argument("--db", type=Path, default=db_default)
    au.add_argument("--request", required=True)
    args = p.parse_args(argv)

    conn = store.connect(args.db)
    try:
        if args.cmd == "seed":
            for req in store.seed(conn, args.fixture):
                emails = intake.log_request(conn, req["request_id"], req["received_at"],
                                            req["email_body"])
                print(f"logged {req['request_id']}: {', '.join(emails)}")
        elif args.cmd == "plan":
            result = engine.plan(conn, args.request, now=args.now)
            for i in result.items:
                print(f"{i.action.upper():6} {i.system:16} {i.record_id:8} {i.label}  ({i.reason})")
            if result.deletions:
                print(f"dry run only: {len(result.deletions)} deletion(s) await approval "
                      f"(plan {result.digest})")
            else:
                print("nothing to delete: request closed")
        elif args.cmd == "approve":
            try:
                out = engine.approve(conn, args.request, approver=args.by, now=args.now)
            except (engine.ApprovalError, engine.StalePlanError) as exc:
                p.error(str(exc))
            print(f"{out.status}: deleted {out.deleted}, kept {list(out.kept)}")
        elif args.cmd == "status":
            for rid, due, status, operator, done, summary in conn.execute(
                    "SELECT request_id, due_date, status, operator, completed_at, summary_json "
                    "FROM requests ORDER BY received_at"):
                left = (date.fromisoformat(due) - args.today).days
                flag = "" if status == "Done" else (" OVERDUE" if left < 0 else
                                                    f" ({left} days left)")
                extra = f" by {operator} on {done}: {json.loads(summary)}" if done else ""
                print(f"{rid}  due {due}  {status}{flag}{extra}")
        elif args.cmd == "audit":
            for row in conn.execute("SELECT at, actor, event, system, record_id, detail "
                                    "FROM audit_log WHERE request_id = ? ORDER BY id",
                                    (args.request,)):
                print(" | ".join("" if v is None else str(v) for v in row))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
