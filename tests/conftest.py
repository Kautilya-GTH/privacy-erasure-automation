from pathlib import Path

import pytest

from src import intake, store

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "systems.json"


@pytest.fixture
def conn():
    c = store.connect(":memory:")
    for req in store.seed(c, FIXTURE):
        intake.log_request(c, req["request_id"], req["received_at"], req["email_body"])
    yield c
    c.close()
