"""Copy the clauses and their vectors into Postgres. Run after editing a clause: python load_db.py

rules/clauses.yaml stays the master copy, and it alone says which clauses are checked.
"""
import db
from search import clause_vectors, key_of, load_clauses, searchable


def rows() -> list[tuple]:
    clauses = load_clauses(include_unchecked=True)
    texts = [searchable(clause) for clause in clauses]
    return [(clause["id"], key_of(text), clause["topic"], clause["text"], vector)
            for clause, text, vector in zip(clauses, texts, clause_vectors(texts))]


if __name__ == "__main__":
    if not db.address():
        raise SystemExit("Set DATABASE_URL first, in .env")
    new = rows()
    with db.connect(db.address()) as connection:
        db.save(connection, new)
        print(connection.execute("SELECT count(*) FROM clauses").fetchone()[0], "clauses in the database")
