from pathlib import Path

import numpy as np
import pytest

import rules
from llm import ModelError
from tests.test_app import open_app, words
from bill import build
from tests.samples import SAMPLE, SUMMARY

SOURCE = Path(__file__).parent.parent


def down(*args):
    raise ModelError("busy")


@pytest.fixture
def keywords_only(monkeypatch):
    monkeypatch.setattr(rules, "embed", down)


def test_the_rules_never_reach_the_answers_or_the_csv_files():
    for file in ("answers.py", "assistant.py", "run.py", "reader.py", "bill.py", "checks.py"):
        assert "rules" not in [word for line in (SOURCE / file).read_text(encoding="utf-8").splitlines()
                               if line.startswith(("import", "from")) for word in line.split()], file


def test_only_checked_clauses_are_used_and_each_has_a_saved_vector():
    clauses = rules.load_clauses()
    assert clauses and all(clause["checked"] is True for clause in clauses)
    assert all(rules.key_of(rules.searchable(clause)) in rules.saved_vectors() for clause in clauses)


def test_clauses_fit_the_provider_and_month(keywords_only):
    ids = [c["id"] for c in rules.search("quarterly adjustment", "IESCO", "2026-09")]
    assert "qta-2026-09" in ids and "qta-2026-06" not in ids
    lesco, iesco = ([c["id"] for c in rules.load_clauses() if rules.in_force(c, p, "2026-09")] for p in ("LESCO", "IESCO"))
    assert "electricity-duty" in lesco and "electricity-duty" not in iesco and "late-payment-gepco" not in lesco + iesco


def test_meaning_finds_a_clause_without_shared_words(monkeypatch):
    target = next(c for c in rules.load_clauses() if c["id"] == "instalments")
    monkeypatch.setattr(rules, "embed", lambda text: rules.saved_vectors()[rules.key_of(rules.searchable(target))])
    monkeypatch.setattr(rules, "rerank", down)
    assert target in rules.search("zzz", "LESCO", "2026-09")
    monkeypatch.setattr(rules, "rerank", lambda question, texts: list(np.arange(len(texts))))
    assert len(rules.search("zzz", "LESCO", "2026-09")) == rules.SHOWN


CLAUSES = [{"text": "Pay within 15 days."}, {"text": "The rate is 18%."}]


@pytest.mark.parametrize("text, good", [
    ("Pay within 15 days [R1].", True), ("Pay within 15 days. [R1]", True), ("It is 15 days. [R1] The rate is 18%. [R2]", True),
    ("It is 15 days [R1]. The rate is 18% [R2].", True), ("It is 15 days, at 18% [R1][R2].", True),
    ("The rate is 18%. [R1]", False), ("Pay soon. [R3]", False), ("Pay soon.", False), ("", False),
    ("Pay soon. [R1] It is legal.", False), ("Pay soon [R1]. It is legal.", False), ("It is legal. Pay soon [R1].", False),
    ("Pay soon [R1].\nNONE", False)])
def test_each_sentence_needs_a_real_source(text, good):
    assert rules.supported(text, CLAUSES) is good


def test_a_stray_none_after_an_answer_is_dropped(keywords_only, monkeypatch):
    monkeypatch.setattr(rules, "chat", lambda *a, **k: "It corrects an earlier month [R1].  \nNONE")
    assert rules.background("fuel adjustment", "IESCO", "2026-09").message == "It corrects an earlier month [1]."


def test_an_unsupported_explanation_is_replaced_by_the_rules(keywords_only, monkeypatch):
    monkeypatch.setattr(rules, "chat", lambda *a, **k: "The fee is 999 rupees. [R1]")
    found = rules.background("fuel adjustment", "IESCO", "2026-09")
    assert "999" not in found.message and found.clauses and not found.explained


def test_a_checked_explanation_lists_only_the_rules_it_used(keywords_only, monkeypatch):
    monkeypatch.setattr(rules, "chat", lambda *a, **k: "It corrects an earlier month. [R2]")
    found = rules.background("fuel adjustment", "IESCO", "2026-09")
    assert found.explained and found.message.endswith("[1]") and len(found.clauses) == 1


def test_no_rule_and_k_electric(keywords_only, monkeypatch):
    assert rules.background("fuel adjustment", "KE", "2026-09").message == rules.NOT_COLLECTED     # no model call
    monkeypatch.setattr(rules, "chat", lambda *a, **k: "NONE")
    assert rules.background("fuel adjustment", "IESCO", "2026-09").clauses == []


def rules_input(app):
    return next(box for box in app.chat_input if box.placeholder == "Type a question about the rules")


def test_k_electric_bills_have_no_rules_chat():
    app = open_app(build(SAMPLE))
    assert rules.NOT_COLLECTED in words(app) and len(app.chat_input) == 1


def test_the_panel(keywords_only, monkeypatch):
    monkeypatch.setattr(rules, "chat", lambda *a, **k: "It corrects an earlier month. [R1]")
    app = open_app(build(SUMMARY))
    for question in ("What is a fuel adjustment?", "What is GST?"):
        rules_input(app).set_value(question).run()
    assert not app.exception and "It corrects an earlier month. [1]" in words(app) and "never used in the answers" in words(app)
    case = app.session_state["cases"]["0"]
    assert len(case["lookups"]) == 2 and case["chat"] == []      # kept apart from the customer's chat
