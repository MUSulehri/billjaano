"""Find the clauses that answer a question, among the rules that were in force for that bill."""
import hashlib
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

import db
import llm
from calculator import CITIES
from escalate import K_ELECTRIC

CLAUSES = Path(__file__).parent / "rules" / "clauses.yaml"
VECTORS = Path(__file__).parent / "rules" / "vectors.npz"
METHODS = ("keywords", "meaning", "both", "reranked")
CANDIDATES = 10   # how many clauses the reranker reads


def load_clauses(path=CLAUSES, include_unchecked=False) -> list[dict]:
    """Clauses with their document filled in. Only the ones a person has checked, except when scoring the search."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return [{**clause, "document": data["documents"][clause["document"]]} for clause in data["clauses"]
            if include_unchecked or clause["checked"]]


def covers(clause: dict, month: str, company: str | None) -> bool:
    name = (company or "").upper()
    if K_ELECTRIC.match(re.sub(r"[^A-Z]", "", name)):
        return False   # its rules differ, and none are collected
    companies = clause.get("companies")
    if companies and not any(code in name or CITIES.get(code, code) in name for code in companies):
        return False
    return (clause.get("from") or "") <= month <= (clause.get("to") or "9999-12")


def searchable(clause: dict) -> str:
    return f"{clause['topic']}. {', '.join(clause['also'])}. {clause['text']}"


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def keyword_scores(question: str, texts: list[str]) -> list[float]:
    """BM25: a shared word counts for more when few clauses use it, and for less in a long clause."""
    documents = [Counter(words(text)) for text in texts]
    average = sum(sum(d.values()) for d in documents) / len(documents)
    used_in = Counter(word for d in documents for word in d)
    scores = []
    for d in documents:
        length = 1.5 * (0.25 + 0.75 * sum(d.values()) / average)
        scores.append(sum(math.log(1 + (len(documents) - used_in[w] + 0.5) / (used_in[w] + 0.5))
                          * d[w] * 2.5 / (d[w] + length) for w in set(words(question)) if d[w]))
    return scores


@lru_cache(maxsize=2)
def _saved_vectors(path: str, _changed: int) -> dict:
    with np.load(path) as file:
        return dict(zip(file["keys"].tolist(), file["vectors"]))


def key_of(text: str) -> str:
    """Changes with the text and the model, so an old vector is never used for a new text."""
    return hashlib.sha256(f"{llm.EMBEDDER}\n{text}".encode()).hexdigest()


def clause_vectors(texts: list[str], path=VECTORS) -> np.ndarray:
    """Vectors saved with the project, so only new or changed clauses are sent to the model."""
    keys = [key_of(text) for text in texts]
    path = Path(path)
    saved = dict(_saved_vectors(str(path), path.stat().st_mtime_ns)) if path.exists() else {}
    missing = [i for i, key in enumerate(keys) if key not in saved]
    if missing:
        for i, vector in zip(missing, llm.embed([texts[i] for i in missing])):
            saved[keys[i]] = np.asarray(vector, dtype=np.float32)
        np.savez_compressed(path, keys=np.array(list(saved)), vectors=np.array(list(saved.values()), dtype=np.float32))
    return np.array([saved[key] for key in keys])


def meaning_scores(texts: list[str], vector, path=VECTORS) -> list[float]:
    """How close each text is to the question, from Postgres if it is set up and answers, or else from the file."""
    keys = [key_of(text) for text in texts]
    found = db.similarities(keys, vector)
    if found is not None:
        return [found[key] for key in keys]
    return (clause_vectors(texts, path) @ np.asarray(vector)).tolist()


def best_first(scores) -> list[int]:
    return sorted(range(len(scores)), key=lambda i: -scores[i])


def merged(*rankings: list[int]) -> list[float]:
    """Reciprocal rank fusion: a clause near the top of either list does well."""
    scores = [0.0] * len(rankings[0])
    for ranking in rankings:
        for place, i in enumerate(ranking):
            scores[i] += 1 / (60 + place)
    return scores


def search(question: str, month: str, company: str | None, clauses: list[dict], method="both", limit=5,
           vector=None, vectors_path=VECTORS) -> list[tuple[dict, float]]:
    """The best clauses with their scores. vector is the question's, if it is already known."""
    clauses = [clause for clause in clauses if covers(clause, month, company)]
    if not clauses:
        return []
    texts = [searchable(clause) for clause in clauses]
    if method != "meaning":
        keywords = keyword_scores(question, texts)
    if method == "keywords":
        scores = keywords
    else:
        vector = llm.embed([question])[0] if vector is None else vector
        scores = meaning_scores(texts, vector, vectors_path)
        if method in ("both", "reranked"):
            # A keyword score of 0 says nothing, so those clauses keep the order found by meaning.
            by_meaning = best_first(scores)
            matched = [i for i in best_first(keywords) if keywords[i] > 0]
            scores = merged(by_meaning, matched + [i for i in by_meaning if i not in matched])
    order = best_first(scores)
    if method == "reranked":
        order = order[:CANDIDATES]
        again = llm.rerank(question, [texts[i] for i in order])
        scores = dict(zip(order, again))
        order.sort(key=lambda i: -scores[i])
    return [(clauses[i], float(scores[i])) for i in order[:limit]]
