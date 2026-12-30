"""Puts the source folder on the import path and stops tests from calling a real model."""
import pytest

import assistant
import reader
import rules


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("A test tried to call the model")
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.setattr(reader, "chat", blocked)
    monkeypatch.setattr(assistant, "chat", blocked)
    for name in ("chat", "embed", "rerank"):
        monkeypatch.setattr(rules, name, blocked)
