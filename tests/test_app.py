"""Drive the real screen without a browser or a model."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from test_core import june_bill, mepco_bill

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def open_app(fields):
    app = AppTest.from_file(APP, default_timeout=30)
    app.session_state["digest"] = None
    app.session_state["fields"] = fields
    app.run()
    assert not app.exception
    return app


def test_app_decides_protected_by_itself():
    app = open_app(june_bill(protected=None).model_dump_json())
    assert not app.radio
    assert "Not protected. 339 units" in app.info[0].value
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
    app = open_app(mepco_bill(energy="31052.90").model_dump_json())
    rows = app.table[0].value.set_index("charge")
    assert rows.loc["energy", "printed"] == "31052.90" and rows.loc["energy", "calculated"] == "26742.15"
    assert "total" in rows.index
    assert "Type what the photo shows" in app.info[-1].value
    # It is still referred, but it can be discussed.
    assert "The printed charges differ" in app.warning[0].value
    assert not app.success and app.text_input


def test_unsupported_bills_show_no_calculated_charges():
    app = open_app(mepco_bill(energy="31052.90").model_copy(update={"pro_rata": True}).model_dump_json())
    assert "Pro-rata bill" in app.warning[0].value and not app.table


def test_a_bill_that_was_not_read_cannot_be_discussed():
    assert not open_app(june_bill(units=None).model_dump_json()).text_input


def test_history_with_a_lost_digit_is_pointed_out():
    rows = [{"month": "2025-05", "units": 23, "bill": "11577"}]
    app = open_app(june_bill(history=rows).model_dump_json())
    assert "May 2025" in app.info[-1].value and app.success
    assert not any("23 last month" in text.value for text in app.markdown)


def test_broken_text_shows_an_error():
    app = open_app("{broken")
    assert app.error and app.text_area[0].value == "{broken"
