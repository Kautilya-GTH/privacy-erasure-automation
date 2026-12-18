from src import intake


def test_extract_normalizes_dedupes_and_skips_staff_domains():
    text = ("Erase Jane.Doe@Example.com and jane.doe@example.com. Also jdoe+x@example.org. "
            "cc ae.rosa@vendor.example")
    assert intake.extract_emails(text) == ["jane.doe@example.com", "jdoe+x@example.org"]


def test_log_request_sets_due_date_and_is_idempotent(conn):
    row = conn.execute("SELECT due_date, status FROM requests WHERE request_id = 'RTBF-0001'"
                       ).fetchone()
    assert row == ("2026-04-01", "New")
    again = intake.log_request(conn, "RTBF-0001", "2026-03-02", "different body x@example.com")
    assert again == ["jane.doe@example.com", "jdoe.personal@example.org"]
    assert conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 3
