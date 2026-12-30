import re

import pytest

import assistant
from answers import INTENTS
from bill import build
from tests.samples import SAMPLE, SUMMARY, changed


def say(name, data):
    return INTENTS[name][1](build(data))


def test_highest_month_gives_both_readings_of_12_months():
    assert "July 2025 was the highest, with 239 units" in say("highest_month", SAMPLE)
    old = changed(SUMMARY)
    old["history"][0]["units"] = "900"
    text = say("highest_month", old)
    assert "September 2025 was the highest, with 900" in text and "July 2026 with 170" in text


def test_fuel_adjustment():
    assert "PKR 125.27" in say("fuel_adjustment", SAMPLE) and "February 2026" in say("fuel_adjustment", SAMPLE)
    assert "PKR 200" in say("fuel_adjustment", SUMMARY) and "July 2026" in say("fuel_adjustment", SUMMARY)
    assert "does not show" in say("fuel_adjustment", changed(SUMMARY, total_fpa=None))


def test_late_payment():
    text = say("late_payment", SAMPLE)
    for part in ("PKR 143.03", "PKR 3,574", "PKR 286.06", "PKR 3,716", "24 April 2026", "21 April 2026"):
        assert part in text
    unclear = say("late_payment", changed(SUMMARY, late_payment=[
        {"until": "01--CT", "surcharge": "100", "payable": "2700"}, {"surcharge": "200", "payable": "2800"}]))
    assert "not printed clearly" in unclear and "PKR 200" in unclear
    assert "No late payment surcharge" in say("late_payment", changed(SUMMARY, payable_within_due_date="54770CR"))


def test_same_month_last_year():
    text = say("same_month_last_year", SAMPLE)
    assert text.startswith("Yes") and "10 units" in text and "7.1%" in text and "141" in text


def test_average():
    text = say("average_usage", SUMMARY)     # 1,040 / 12
    assert "86.7 units" in text and "1,040" in text and "13.3 units" in text and "15.4%, above" in text


def test_summer_and_winter_uses_the_latest_months():
    text = say("summer_and_winter", SUMMARY)     # 150 + 170 + 130 against 50 x 3
    assert "300 more units" in text and "450" in text and "150 units (December 2025 50" in text


def test_payment_record():
    text = say("payment_record", SUMMARY)
    assert text.startswith("No") and "May 2026 (PKR 1,000)" in text and "11 were paid in full" in text
    short = say("payment_record", SAMPLE)
    assert short.startswith("Yes, for the 3 months shown") and "only 3 months, not 12" in short
    credit = changed(SUMMARY, history=[{"month": "Aug26", "units": "-5", "bill": "-100", "payment": None}])
    assert "nothing to pay" in say("payment_record", credit)


def test_recent_trend():
    assert "gone up each month" in say("recent_trend", SAMPLE)
    text = say("recent_trend", SUMMARY)
    assert "gone down each month" in text and "70 units, or about 41.2%" in text


def test_estimates_are_labelled_and_worked_out():
    text = say("next_month_units", SUMMARY)     # (90 + 133.3) / 2
    assert text.startswith("Estimate") and "112 units in October 2026" in text
    text = say("cost_of_last_month", SUMMARY)   # 2,600 / 100 x 130
    assert text.startswith("Estimate") and "PKR 3,380" in text and "PKR 26 per unit" in text and "PKR 3,000" in text
    text = say("monthly_budget", SUMMARY)       # 18,000 / 12, and 17,000 / 12 without the unpaid month
    assert "PKR 1,500 a month" in text and "PKR 1,417 a month" in text
    text = say("monthly_budget", SAMPLE)        # 11,570.61 / 450 units x 157.25 units
    assert "only 4 months" in text and "PKR 25.71 per unit" in text and "PKR 4,043" in text


def test_connection_type():
    assert "standard connection" in say("connection_type", SAMPLE)
    assert say("connection_type", changed(SAMPLE, net_metering_text="Net Metering Benefit")).startswith("This is a net-metered")


@pytest.mark.parametrize("name", INTENTS)
def test_an_unreadable_bill_never_crashes_or_invents_a_figure(name):
    text = say(name, {})
    assert text and (name == "connection_type" or not re.search(r"PKR \d", text))


def test_the_guide_sample_answers_are_in_the_facts():
    facts = assistant.facts_for(build(SAMPLE))
    for figure in ("83.4%", "PKR 22.72", "PKR 18.94", "36.8%", "88 less"):
        assert figure in facts


def test_known_questions_need_no_model():
    for name, (question, _) in INTENTS.items():
        assert assistant.route(question.upper()) == name


def test_free_question_rejects_invented_numbers(monkeypatch):
    replies = iter(["other", "It is PKR 9,999.", "It is PKR 9,999."])
    monkeypatch.setattr(assistant, "chat", lambda *a, **k: next(replies))
    assert assistant.answer(build(SAMPLE), "What are my taxes?") == assistant.CANNOT


def test_free_question_uses_the_facts(monkeypatch):
    replies = iter(["other", "Your taxes are PKR 569.62."])
    monkeypatch.setattr(assistant, "chat", lambda *a, **k: next(replies))
    assert assistant.answer(build(SAMPLE), "What are my taxes?") == "Your taxes are PKR 569.62."


def test_router_choices(monkeypatch):
    monkeypatch.setattr(assistant, "chat", lambda *a, **k: "`late_payment`.")
    assert "PKR 143.03" in assistant.answer(build(SAMPLE), "Der se bill bharun to?")
    monkeypatch.setattr(assistant, "chat", lambda *a, **k: "off_topic")
    assert assistant.answer(build(SAMPLE), "Who won the match?") == assistant.OFF_TOPIC


def test_draft_falls_back_when_a_figure_changes(monkeypatch):
    monkeypatch.setattr(assistant, "chat", lambda *a, **k: "Hello, you owe PKR 1.")
    assert "PKR 143.03 is added" in assistant.draft_reply("Late?", "PKR 143.03 is added")


@pytest.mark.parametrize("question", ["How does my usage compare with July 2025?", "What did I use in may 2025?"])
def test_a_named_month_is_not_given_a_prepared_answer(question):
    assert assistant.route(question) == "other"      # decided in code, so the blocked model is not called
