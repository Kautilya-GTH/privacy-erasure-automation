# Privacy erasure automation (Right to be Forgotten)

**Finds a person's records across sales tools and erases them, keeps customer call recordings, and never deletes anything without a named person's approval.**

When someone asks to be forgotten, an operator has to log the request, pull out their email addresses, search each one in the sales-engagement tool and the call-recording tool, delete what's found, keep recordings of real customer conversations, and close the request with a date and a name. Done by hand, it's slow and easy to miss. This automates every step except the decision to delete.

> **About this repo.** I designed and built this automation. This repo is a public reference implementation of the pattern. It runs on **synthetic data only** and contains no employer code, data, request records or internal configuration. It makes no claims about production use or time saved.

## How it works

```
 request email ──► intake      log it in the tracking app (status New, due date set)
                               extract addresses: lower-cased, de-duplicated, staff domains removed
        │
        ▼
 plan (dry run)     search every address in every system
                    decide per record:   prospect / contact                → DELETE
                                         recording, prospect or internal   → DELETE
                                         recording, customer conversation  → KEEP
                    store the plan + its fingerprint   status: Awaiting approval
                    nothing found? → close as Done, nothing to approve
        │
        ▼
 approve            a named person (never "automation") approves
                    the plan is rebuilt; if anything changed since the dry run → refused
                    delete exactly what was planned · keep customer recordings
        │
        ▼
 verify + write back   re-search: nothing deletable left → Done (date, operator, summary)
                       something left → Needs attention
        │
        ▼
 audit log          every search, decision, approval, deletion, keep and check;
                    append-only (updates and deletes are blocked in the database)
```

| Step | In the real setup | In this repo |
|---|---|---|
| Intake | Request email arrives from the request-tracking app; logged there | `seed` logs the synthetic requests |
| Sales-engagement search/delete | Outreach API | `SalesEngagement` adapter over a `prospects` table |
| Call-recording search/delete | Gong API | `CallRecordings` adapter over a `recordings` table |
| Keep rule | Recordings from real customers are retained | `conversation_type = customer` → keep |
| Write-back | Status, date and operator on the tracking record | `requests` table |

Adapters share one small interface (`search(email)`, `delete(record_id)`), so adding a third system means writing one class.

## Guardrails

- **Dry run first, always.** `plan` deletes nothing.
- **Human approval.** Deletions run only after a named person approves; the automation can't approve itself.
- **No surprises between dry run and approval.** The approved plan has a fingerprint. If the systems changed since the dry run, approval is refused and the dry run must be repeated.
- **Only planned records are deleted.** Other people's records are never touched.
- **Verified, not assumed.** After deleting, every address is searched again. Anything left marks the request *Needs attention* instead of *Done*.
- **Append-only audit trail.** Database triggers block edits and deletes on the log.
- **Deadlines tracked.** Each request gets a due date (`RESPONSE_DAYS`, a placeholder to set from your own policy), and `status` flags overdue requests.

## Quick start

```bash
pip install -e ".[dev]"

python -m src.cli seed
python -m src.cli plan    --request RTBF-0001 --now 2026-03-03     # dry run
python -m src.cli approve --request RTBF-0001 --by "A. Operator" --now 2026-03-04
python -m src.cli plan    --request RTBF-0003 --now 2026-03-03     # nothing found: auto-closed
python -m src.cli status  --today 2026-04-10                       # RTBF-0002 is overdue
python -m src.cli audit   --request RTBF-0001

ruff check . && pytest -q
```

### Example (synthetic)

```
DELETE call_recordings  REC-9001 recording 'Discovery call' (prospect)
KEEP   call_recordings  REC-9002 recording 'Quarterly business review' (customer)
DELETE sales_engagement P-100    prospect in 'Q1 webinar follow-up'
DELETE sales_engagement P-101    prospect in 'Newsletter'
dry run only: 3 deletion(s) await approval (plan a962a490962a1b2b)

Done: deleted {'call_recordings': 1, 'sales_engagement': 2}, kept ['REC-9002']
```

## Notes

- This is an engineering pattern, not legal advice. Retention rules (such as keeping customer conversations) and response deadlines must come from your own legal and privacy teams.
- Whether a kept recording should also have the requester's details redacted is a policy decision; the adapter interface leaves room for it.

## Project layout

```
fixtures/systems.json   synthetic requests, prospects and call recordings
src/store.py            tracking app, systems, plans, append-only audit log (SQLite)
src/intake.py           log requests, due dates, address extraction
src/adapters.py         sales-engagement and call-recording adapters (search/delete)
src/engine.py           dry-run plan, approval, execution, verification, write-back
src/cli.py              seed · plan · approve · status · audit
```

## Tests

14 tests cover address extraction, idempotent intake, dry runs that delete nothing, the customer-recording keep rule, the named-approver rule, approval without a dry run, stale plans, auto-close when nothing is found, re-run protection, failed deletions flagged as *Needs attention*, and the append-only audit log.

## License

MIT. See [LICENSE](LICENSE).
