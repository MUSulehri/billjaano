# This file also lets pytest import the modules in this folder.
import pytest

import explain


@pytest.fixture(autouse=True)
def no_clauses(monkeypatch):
    """Clauses are searched with a hosted model, so tests that need them bring their own."""
    monkeypatch.setattr(explain, "load_clauses", lambda include_unchecked=False: [])
