"""Drive the real screen without a browser or a model."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from test_core import june_bill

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


def test_broken_text_shows_an_error():
    app = open_app("{broken")
    assert app.error and app.text_area[0].value == "{broken"
