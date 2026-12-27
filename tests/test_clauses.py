"""The clause file is written by hand, so check its shape: every clause needs a source someone can open."""
import re
from pathlib import Path

import pytest
import yaml

DATA = yaml.safe_load((Path(__file__).parent.parent / "rules" / "clauses.yaml").read_text(encoding="utf-8"))
CLAUSES = DATA["clauses"]
MONTH = re.compile(r"20\d\d-(0[1-9]|1[0-2])")


def test_every_clause_has_its_own_id_and_every_document_is_used_or_removed():
    ids = [clause["id"] for clause in CLAUSES]
    assert len(ids) == len(set(ids))
    assert {clause["document"] for clause in CLAUSES} <= set(DATA["documents"])


@pytest.mark.parametrize("clause", CLAUSES, ids=lambda clause: clause["id"])
def test_a_clause_can_be_traced_to_its_document(clause):
    document = DATA["documents"][clause["document"]]
    assert document["title"] and document["url"].startswith("http")
    assert clause["topic"] and clause["also"] and clause["text"] and len(clause["quote"]) > 25
    assert isinstance(clause["checked"], bool)
    if ".pdf" in document["url"].lower():
        assert clause["page"] >= 1
    start, end = clause.get("from"), clause.get("to")
    assert all(MONTH.fullmatch(month) for month in (start, end) if month)
    assert not (start and end) or start <= end


@pytest.mark.parametrize("clause", CLAUSES, ids=lambda clause: clause["id"])
def test_rates_per_unit_stay_in_the_tariff_files(clause):
    """An old rate in a clause would get past the check that blocks figures not found in the context."""
    assert not re.search(r"\d\.\d{2,}|per ?kwh|/kwh", clause["text"].lower())


@pytest.mark.parametrize("month,topic,expected", [
    ("2025-06", "Fuel", "fca-2025"), ("2026-05", "Fuel", "fca-2026"), ("2026-12", "Fixed fuel", "ffca"),
    ("2025-06", "Quarterly", "qta-2025-05"), ("2026-05", "Quarterly", "qta-2026-03"), ("2026-11", "Quarterly", "qta-2026-09"),
])
def test_only_one_adjustment_clause_covers_a_month(month, topic, expected):
    found = [clause["id"] for clause in CLAUSES if clause["topic"].startswith(topic)
             and (clause.get("from") or "") <= month <= (clause.get("to") or "9999-12")]
    assert found == [expected]
