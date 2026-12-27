"""Drive the real screen without a browser or a model."""
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

import explain
from schema import Bill
from test_core import june_bill, mepco_bill

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def open_app(fields):
    app = AppTest.from_file(APP, default_timeout=30)
    app.session_state["fields"] = fields
    app.run()
    assert not app.exception
    return app


def button(app, label):
    return next(item for item in app.button if item.label == label)


def test_app_decides_protected_by_itself():
    app = open_app(june_bill(protected=None).model_dump_json())
    assert not app.radio
    assert any("Not protected. 339 units" in text.value for text in app.markdown)
    assert app.success and not app.warning


def test_bill_is_referred_when_it_does_not_settle_it():
    fields = june_bill(protected=None, units=150, previous_reading=None, printed={}).model_dump_json()
    app = open_app(fields)
    assert "Could not tell if this customer is protected" in app.warning[0].value
    assert "Missing fields" not in app.warning[0].value and not app.info


def test_a_month_without_rates_is_named_as_the_reason():
    app = open_app(june_bill(protected=None, billing_month="2020-11", total_payable=None).model_dump_json())
    assert "No tariff file covers 2020-11" in app.warning[0].value
    assert "Missing fields: total_payable" in app.warning[0].value and "protected" not in app.warning[0].value


def test_misread_charges_are_shown_beside_the_calculated_ones():
    app = open_app(mepco_bill(energy="31052.90", qta=None).model_dump_json())
    rows = app.table[0].value.set_index("charge")
    assert rows.loc["energy", "printed"] == "31052.90" and rows.loc["energy", "calculated"] == "26742.15"
    assert "total" in rows.index and rows.loc["qta", "printed"] == "blank"
    assert "Type what the photo shows" in app.info[-1].value
    # It is still referred, but it can be discussed.
    assert "The printed charges differ" in app.warning[0].value
    assert not app.success and button(app, "Why is this bill so high?")


def test_unsupported_bills_show_no_calculated_charges():
    app = open_app(mepco_bill(energy="31052.90").model_copy(update={"pro_rata": True}).model_dump_json())
    assert "Pro-rata bill" in app.warning[0].value and not app.table


def say(app, text):
    app.chat_input[0].set_value(text).run()
    assert not app.exception
    return app


def shown(app):
    return [text.value for message in app.chat_message for text in message.markdown]


def test_a_bill_that_was_not_read_cannot_be_discussed(monkeypatch):
    monkeypatch.setattr(explain, "explain", None)   # calling it would fail
    app = say(open_app(june_bill(units=None).model_dump_json()), "Why?")
    assert "Fill in the billing month and units" in app.info[-1].value and not app.error
    app = say(open_app(Bill().model_dump_json()), "Why?")
    assert "Attach a bill photo first" in app.info[-1].value


def test_the_chat_is_kept_and_passed_to_the_next_question(monkeypatch):
    calls = []
    monkeypatch.setattr(explain, "explain",
                        lambda question, *_, earlier, **__: calls.append(list(earlier)) or f"Reply to {question}")
    app = open_app(june_bill().model_dump_json())
    say(say(app, "Why?"), "And last month?")
    assert calls == [[], [("Why?", "Reply to Why?")]]
    assert shown(app)[-4:] == ["Why?", "Reply to Why?", "And last month?", "Reply to And last month?"]


def test_changing_a_field_clears_answers_based_on_the_old_figures(monkeypatch):
    monkeypatch.setattr(explain, "explain", lambda *_, **__: "Old reply")
    app = say(open_app(june_bill().model_dump_json()), "Why?")
    assert "Old reply" in shown(app)
    app.text_area[0].set_value(june_bill(fca_units=199).model_dump_json()).run()
    assert "Old reply" not in shown(app) and not app.exception


def test_new_bill_clears_everything(monkeypatch):
    monkeypatch.setattr(explain, "explain", lambda *_, **__: "Old reply")
    app = say(open_app(june_bill().model_dump_json()), "Why?")
    button(app, "New bill").click().run()
    assert not app.exception and not app.chat_message and not app.success
    assert json.loads(app.text_area[0].value)["units"] is None


def test_an_example_question_is_asked_with_one_click(monkeypatch):
    monkeypatch.setattr(explain, "explain", lambda question, *_, **__: f"Reply to {question}")
    app = open_app(june_bill().model_dump_json())
    button(app, "Why is this bill so high?").click().run()
    assert "Reply to Why is this bill so high?" in shown(app)


def test_history_with_a_lost_digit_is_pointed_out():
    rows = [{"month": "2025-05", "units": 23, "bill": "11577"}]
    app = open_app(june_bill(history=rows).model_dump_json())
    assert "May 2025" in app.info[-1].value and app.success
    assert not any("23 last month" in text.value for text in app.markdown)


def test_a_public_link_asks_for_the_access_code(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "right-code")
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert not app.chat_input and not app.text_area
    app.text_input[0].set_value("wrong").run()
    assert "not right" in app.error[0].value and not app.chat_input
    app.text_input[0].set_value("right-code").run()
    assert app.chat_input and not app.text_input and not app.exception


def test_new_bill_is_linked_to_the_file_picker():
    app = open_app("{}")
    script = next(item.proto.body for item in app.get("html") if "<script>" in item.proto.body)
    assert f".st-key-{button(app, 'New bill').key} button" in script


def test_broken_text_shows_an_error():
    app = open_app("{broken")
    assert app.error and app.text_area[0].value == "{broken"
