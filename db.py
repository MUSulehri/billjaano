"""Search by meaning in Postgres with pgvector. Without DATABASE_URL, search.py uses the saved file instead."""
import logging
import os
import threading
import time

import psycopg
from dotenv import load_dotenv

from llm import ENV_FILE

PAUSE = 300   # seconds to leave the database alone after it fails, so replies do not wait for it each time
SIZE = 1024   # numbers in one BGE-M3 vector

_lock = threading.Lock()
_connection = None
_paused_until = 0.0


def address() -> str | None:
    load_dotenv(ENV_FILE)
    return os.environ.get("DATABASE_URL")


def connect(url: str):
    # Neon's pooler can move a session between servers, so nothing is prepared on one of them.
    return psycopg.connect(url, autocommit=True, connect_timeout=5, tcp_user_timeout=5000, prepare_threshold=None)


def as_vector(numbers) -> str:
    return "[" + ",".join(str(float(n)) for n in numbers) + "]"


def save(connection, rows: list[tuple]):
    """Make the table match the rows: (id, key, topic, text, vector)."""
    with connection.transaction():
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        connection.execute(f"CREATE TABLE IF NOT EXISTS clauses (id text PRIMARY KEY, key text NOT NULL, topic text NOT NULL, "
                           f"text text NOT NULL, embedding vector({SIZE}) NOT NULL)")
        with connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO clauses VALUES (%s, %s, %s, %s, %s::vector) ON CONFLICT (id) DO UPDATE SET "
                "key = excluded.key, topic = excluded.topic, text = excluded.text, embedding = excluded.embedding",
                [(*row, as_vector(vector)) for *row, vector in rows])
        connection.execute("DELETE FROM clauses WHERE id <> ALL(%s)", ([row[0] for row in rows],))


def _ask(keys: list[str], vector) -> dict[str, float]:
    global _connection
    for last_try in (False, True):
        try:
            if _connection is None or _connection.closed:
                _connection = connect(address())
            # <#> is the inner product times -1. The vectors have length 1, so this is the cosine.
            return dict(_connection.execute("SELECT key, -(embedding <#> %s::vector) FROM clauses WHERE key = ANY(%s)",
                                            (as_vector(vector), keys)).fetchall())
        except psycopg.OperationalError:
            # A sleeping database drops open connections, so try once more with a new one.
            _connection = None
            if last_try:
                raise


def similarities(keys: list[str], vector) -> dict[str, float] | None:
    """How close each clause is to the question. Nothing if there is no database, it fails, or it lacks a clause."""
    global _paused_until
    with _lock:
        if not address() or time.monotonic() < _paused_until:
            return None
        try:
            found = _ask(keys, vector)
        except psycopg.Error as error:
            # Log only the kind of error: the message can hold the address.
            logging.warning("The database failed (%s), so the saved vectors are used.", type(error).__name__)
            _paused_until = time.monotonic() + PAUSE
            return None
    if set(keys) - set(found):
        logging.warning("The database is out of date, so the saved vectors are used. Run load_db.py.")
        return None
    return found
