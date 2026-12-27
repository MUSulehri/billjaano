import os

import numpy as np
import psycopg
import pytest

import db
import llm
import load_db
import search

real_database = pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="needs a Postgres with pgvector")


class Connection:
    closed = False

    def __init__(self, answers):
        self.answers = answers

    def execute(self, *_):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return type("Rows", (), {"fetchall": lambda self: answer})()


@pytest.fixture
def connections(monkeypatch):
    """Hand out the given connections in turn. A test fails if it opens more."""
    waiting = []
    monkeypatch.setattr(db, "address", lambda: "postgresql://somewhere")
    monkeypatch.setattr(db, "connect", lambda url: waiting.pop(0))
    monkeypatch.setattr(db, "_connection", None)
    monkeypatch.setattr(db, "_paused_until", 0.0)
    return waiting


def test_a_dropped_connection_is_opened_again(connections):
    connections += [Connection([[("a", 0.5)], psycopg.OperationalError()]), Connection([[("a", 0.7)]])]
    assert db.similarities(["a"], [1.0]) == {"a": 0.5}
    assert db.similarities(["a"], [1.0]) == {"a": 0.7}


def test_a_failing_database_is_left_alone_for_a_while(connections):
    connections += [Connection([psycopg.OperationalError()]), Connection([psycopg.OperationalError()])]
    assert db.similarities(["a"], [1.0]) is None
    assert db.similarities(["a"], [1.0]) is None   # a third connection would fail the test


def test_an_address_never_reaches_the_log(connections, caplog):
    connections += [Connection([psycopg.ProgrammingError("postgresql://user:secret@host")])]
    assert db.similarities(["a"], [1.0]) is None
    assert "ProgrammingError" in caplog.text and "secret" not in caplog.text


@pytest.mark.parametrize("answer", [None, {}])
def test_the_saved_vectors_are_used_without_the_database(monkeypatch, tmp_path, answer):
    monkeypatch.setattr(db, "similarities", lambda keys, vector: answer or None)
    monkeypatch.setattr(llm, "embed", lambda texts: np.array([[1.0, 0.0] if "Fuel" in t else [0.0, 1.0] for t in texts]))
    assert search.meaning_scores(["Fuel", "Duty"], np.array([0.0, 1.0]), tmp_path / "v.npz") == [0.0, 1.0]


def test_an_edited_clause_missing_from_the_database_is_noticed(connections):
    connections += [Connection([[("a", 0.5)]])]
    assert db.similarities(["a", "edited"], [1.0]) is None


@real_database
def test_the_database_agrees_with_the_saved_vectors(monkeypatch):
    url, rows = os.environ["TEST_DATABASE_URL"], load_db.rows()
    monkeypatch.setattr(db, "address", lambda: url)
    monkeypatch.setattr(db, "_connection", None)
    monkeypatch.setattr(db, "_paused_until", 0.0)
    with db.connect(url) as connection:
        db.save(connection, [("gone", *rows[0][1:])] + rows[:3])
        db.save(connection, rows)   # adds the rest and drops the one that is gone
        assert {row[0] for row in connection.execute("SELECT id FROM clauses")} == {row[0] for row in rows}
    question = rows[5][4]
    found = db.similarities([row[1] for row in rows], question)
    assert [found[row[1]] for row in rows] == pytest.approx([float(row[4] @ question) for row in rows], abs=1e-5)
    db._connection.close()
