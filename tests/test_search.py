import httpx2
import numpy as np
import pytest

import llm
import search

CLAUSES = [
    {"id": "old", "topic": "Fuel", "also": ["FCA"], "text": "Uses an earlier month.", "from": "2025-06", "to": "2026-11"},
    {"id": "new", "topic": "Fuel", "also": ["FCA"], "text": "Uses this month.", "from": "2026-12"},
    {"id": "duty", "topic": "Duty", "also": ["ED"], "text": "A tax in Punjab.", "companies": ["FESCO", "MEPCO"]},
    {"id": "parts", "topic": "Instalments", "also": ["qist"], "text": "Pay the bill in parts."},
]


@pytest.fixture
def fake_model(monkeypatch, tmp_path):
    """Every text points towards the topics it mentions, so meanings can be compared without the model."""
    asked = []

    def embed(texts):
        asked.append(texts)
        return np.array([[1.0 * ("Fuel" in t), 1.0 * ("Duty" in t), 1.0 * ("Instal" in t or "split" in t), 0.1] for t in texts])

    monkeypatch.setattr(llm, "embed", embed)
    return asked, tmp_path / "vectors.npz"


def ids(found):
    return [clause["id"] for clause, _ in found]


@pytest.mark.parametrize("clause,month,company,seen", [
    (0, "2026-11", "GEPCO", True), (0, "2026-12", "GEPCO", False), (1, "2026-11", "GEPCO", False), (1, "2027-03", "GEPCO", True),
    (2, "2026-05", "FAISALABAD ELECTRIC SUPPLY COMPANY", True), (2, "2026-05", "Mepco", True), (2, "2026-05", "PESCO", False),
    (2, "2026-05", None, False), (3, "2026-05", None, True), (3, "2026-05", "K-Electric", False),
])
def test_only_rules_in_force_for_the_bill_are_searched(clause, month, company, seen):
    assert search.covers(CLAUSES[clause], month, company) is seen


def test_unchecked_clauses_are_left_out(tmp_path):
    path = tmp_path / "clauses.yaml"
    path.write_text("documents: {d: {title: T, url: U}}\nclauses:\n"
                    "  - {id: a, document: d, checked: true}\n  - {id: b, document: d, checked: false}\n", encoding="utf-8")
    assert [clause["id"] for clause in search.load_clauses(path)] == ["a"]
    assert search.load_clauses(path)[0]["document"]["title"] == "T"
    assert len(search.load_clauses(path, include_unchecked=True)) == 2


def test_an_abbreviation_is_found_by_keyword():
    found = search.search("What is FCA?", "2026-05", "FESCO", CLAUSES, "keywords")
    assert ids(found)[0] == "old" and "new" not in ids(found)


def test_meaning_finds_what_keywords_miss(fake_model):
    _, path = fake_model
    question = "Can I split it?"
    assert search.search(question, "2026-05", "FESCO", CLAUSES, "keywords")[0][1] == 0
    for method in ("meaning", "both"):
        assert ids(search.search(question, "2026-05", "FESCO", CLAUSES, method, vectors_path=path))[0] == "parts"


def test_the_reranker_has_the_last_word(fake_model, monkeypatch):
    _, path = fake_model
    monkeypatch.setattr(llm, "rerank", lambda question, texts: [float("Duty" in text) for text in texts])
    found = search.search("What is FCA?", "2026-05", "FESCO", CLAUSES, "reranked", limit=1, vectors_path=path)
    assert ids(found) == ["duty"] and found[0][1] == 1.0


def test_only_new_clauses_are_sent_to_the_model(fake_model):
    asked, path = fake_model
    first = search.clause_vectors(["Fuel", "Duty"], path)
    again = search.clause_vectors(["Duty", "Fuel", "Instalments"], path)
    assert asked == [["Fuel", "Duty"], ["Instalments"]]
    assert (again[0] == first[1]).all() and (again[1] == first[0]).all()


def test_a_bill_no_rule_covers_finds_nothing(monkeypatch):
    monkeypatch.setattr(llm, "embed", None)   # calling it would fail
    assert search.search("What is FCA?", "2026-05", "K-Electric", CLAUSES) == []


@pytest.mark.parametrize("hangs,works", [(1, True), (2, False)])
def test_a_hanging_reranker_is_asked_twice(monkeypatch, hangs, works):
    calls = []

    class Session:
        def post(self, *_, **__):
            calls.append(1)
            if len(calls) <= hangs:
                raise httpx2.ReadTimeout("slow")
            return type("Response", (), {"json": lambda self: [[{"score": 0.9}]]})()

    monkeypatch.setenv("HF_TOKEN", "token")
    monkeypatch.setattr(llm, "get_session", Session)
    monkeypatch.setattr(llm, "hf_raise_for_status", lambda response: None)
    if works:
        assert llm.rerank("Why?", ["a"]) == [0.9]
    else:
        with pytest.raises(RuntimeError, match="busy"):
            llm.rerank("Why?", ["a"])
    assert len(calls) == 2


def test_the_reranker_is_sent_question_and_clause_together(monkeypatch):
    sent = {}

    class Session:
        def post(self, url, **kwargs):
            sent.update(kwargs, url=url)
            return type("Response", (), {"json": lambda self: [[{"score": 0.9}], [{"score": 0.1}]]})()

    monkeypatch.setenv("HF_TOKEN", "token")
    monkeypatch.setattr(llm, "get_session", Session)
    monkeypatch.setattr(llm, "hf_raise_for_status", lambda response: None)
    assert llm.rerank("Why?", ["a", "b"]) == [0.9, 0.1]
    assert sent["json"] == {"inputs": [{"text": "Why?", "text_pair": "a"}, {"text": "Why?", "text_pair": "b"}]}
    assert sent["url"].endswith(llm.RERANKER)
