import pytest

from src.cli import main


def test_cli_flow(tmp_path, capsys):
    db = str(tmp_path / "r.sqlite")
    assert main(["seed", "--db", db]) == 0
    assert main(["plan", "--db", db, "--request", "RTBF-0001", "--now", "2026-03-03"]) == 0
    assert "dry run only: 3 deletion(s)" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["approve", "--db", db, "--request", "RTBF-0001", "--by", "automation"])
    assert main(["approve", "--db", db, "--request", "RTBF-0001", "--by", "A. Operator",
                 "--now", "2026-03-04"]) == 0
    capsys.readouterr()
    assert main(["status", "--db", db, "--today", "2026-04-10"]) == 0
    out = capsys.readouterr().out
    assert "RTBF-0001  due 2026-04-01  Done by A. Operator" in out
    assert "RTBF-0002  due 2026-04-04  New OVERDUE" in out
    assert main(["audit", "--db", db, "--request", "RTBF-0001"]) == 0
    assert "A. Operator | approved" in capsys.readouterr().out
