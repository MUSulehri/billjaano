# This file also lets pytest import the modules in this folder.
import pytest

import db
import explain


@pytest.fixture(autouse=True)
def no_clauses(monkeypatch):
    """Clauses are searched with a hosted model, so tests that need them bring their own."""
    monkeypatch.setattr(db, "address", lambda: None)   # never the real database in .env
    monkeypatch.setattr(explain, "load_clauses", lambda include_unchecked=False: [])
