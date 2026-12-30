from datetime import date
from decimal import Decimal

import pytest

from bill import build, date_of, last_date, month_of, number
from tests.samples import SAMPLE, SUMMARY, changed


@pytest.mark.parametrize("text, value", [
    ("Rs. 19,964", "19964"), ("38209CR", "-38209"), ("54770 CR", "-54770"), ("-0.41", "-0.41"), ("39411 / 2", "39411"),
    ("0/-1", "0"), ("1156.14", "1156.14"), ("NOT TO BE PAID", None), ("", None), (None, None), ("1910 1981", None)])
def test_number(text, value):
    assert number(text) == (None if value is None else Decimal(value))


@pytest.mark.parametrize("text", ["22nd Sep 2026", "22 SEP 26", "22-Sep-2026", "22/09/26", "22-Sep-26"])
def test_date_of(text):
    assert date_of(text) == date(2026, 9, 22)


@pytest.mark.parametrize("text, value", [
    ("Till 12-OCT-26", date(2026, 10, 12)), ("14-Jul-26-16-Jul-26", date(2026, 7, 16)), ("22-Apr - 24-Apr", date(2026, 4, 24)),
    ("Upto 04/05/26", date(2026, 5, 4)), ("01--CT", None), (None, None)])
def test_last_date(text, value):
    assert last_date(text, date(2026, 4, 21)) == value


def test_last_date_without_a_year_rolls_into_the_next_year():
    assert last_date("02-Jan", date(2026, 12, 30)) == date(2027, 1, 2)


@pytest.mark.parametrize("text", ["Sep26", "SEP 26", "SEP 2026", "Sep-26", "09/26", "2026-09", "September 2026"])
def test_month_of(text):
    assert month_of(text) == "2026-09"


def test_sample_bill_matches_the_guide():
    data = build(SAMPLE).level1()
    assert data["bill_month"] == "2026-04" and data["due_date"] == "2026-04-21"
    assert [c["type"] for c in data["charges"]] == ["fixed", "energy", "energy", "quarterly_adjustment", "fpa", "surcharge"]
    assert [t["type"] for t in data["taxes"]] == ["electricity_duty", "gst", "municipal_tax"]
    assert data["arrears"] == -0.53 and data["payable_after_due_date"] == 3716 and data["units_consumed"] == 151
    assert len(data) == 18


def test_summary_layout_has_a_negative_subsidy_and_no_tax_lines():
    data = build(changed(SUMMARY, tax_lines=[{"label": "Taxes 16.18 %", "amount": "400"}])).level1()
    assert data["provider"] == "IESCO" and data["taxes"] == [] and data["total_taxes"] == 400
    assert data["charges"] == [{"type": "energy", "amount": 3000}, {"type": "subsidy", "amount": -1000}]


def test_zero_blank_and_total_lines_are_skipped():
    lines = [{"label": "Subsidies", "amount": "0"}, {"label": "Meter Rent", "amount": None},
             {"label": "Service Rent", "amount": "15"}, {"label": "TOTAL", "amount": "15"},
             {"label": "Net Electricity Charges", "amount": "15"}]
    assert [(c.type, c.amount) for c in build(changed(SUMMARY, charge_lines=lines)).charges] == [("meter_rent", 15)]


def test_taxes_on_fpa_are_taxes():
    lines = [{"label": "GST ON FPA", "amount": "35"}, {"label": "ED ON FPA", "amount": "2.90"},
             {"label": "INCOME TAX ON FPA", "amount": "1"}, {"label": "FURTHER TAX", "amount": "4"}]
    assert [t.type for t in build(changed(SUMMARY, tax_lines=lines)).taxes] == ["gst", "electricity_duty", "income_tax", "other_tax"]


def test_several_meter_rows_give_no_single_reading():
    rows = [{"label": "Energy - Off Peak", "previous": "36", "current": "274", "units": "238"},
            {"label": "Energy - Peak", "previous": "8", "current": "56", "units": "48"}]
    bill = build(changed(SAMPLE, meter_rows=rows, units_consumed="286"))
    assert (bill.previous_reading, bill.current_reading, bill.units_consumed) == (None, None, 286)


def test_credit_bill_has_no_late_amount():
    bill = build(changed(SUMMARY, payable_within_due_date="54770CR", late_payment=[{"surcharge": "0", "payable": "0"}]))
    assert bill.payable_within_due_date == -54770 and bill.payable_after_due_date is None


def test_chart_months_are_counted_back_from_the_bill_month():
    history = build(SAMPLE).history
    assert len(history) == 12 and history[0].month == "2025-04" and history[-1].month == "2026-03"
    assert history[3].units == 239 and history[-1].billed == Decimal("2577.31")


def test_fuel_month_comes_from_the_urdu_sentence_or_the_units():
    assert build(SUMMARY).fpa_month == "2026-07"
    assert build(changed(SUMMARY, fpa_sentence="اکتوبر 26")).fpa_month == "2026-07"      # misread, but 170 units is July
    assert build(changed(SUMMARY, fpa_sentence=None, fpa_units="0")).fpa_month is None
    assert build(changed(SUMMARY, fpa_sentence="جوالی 26", fpa_units=None)).fpa_month == "2026-07"
    assert build(changed(SUMMARY, fpa_sentence="شوال 26 یونٹس 170 روپے 200", fpa_units=None)).fpa_month == "2026-07"
    # 1000 is a subsidy amount here, and matches no month.
    assert build(changed(SUMMARY, fpa_sentence="سبسڈی 1000", fpa_units=None)).fpa_month is None
    assert build(changed(SUMMARY, fpa_sentence="جولائی 26", fpa_units="0")).fpa_month == "2026-07"


def test_empty_transcript_is_all_null():
    data = build({}).level1()
    assert data["charges"] == [] and data["taxes"] == []
    assert all(value is None for key, value in data.items() if key not in ("charges", "taxes"))


@pytest.mark.parametrize("units, rate, kept", [
    ("88", "1.4235", ("88", "1.4235")), ("151", "1.4235", ("88", "1.4235")),     # units of the wrong line
    ("88", "0.3504", ("88", None)), ("151", "0.3504", (None, None)), (None, None, (None, None))])
def test_fuel_units_and_rate_need_support_from_other_figures(units, rate, kept):
    bill = build(changed(SAMPLE, fpa_units=units, fpa_rate=rate))
    assert (bill.fpa_units, bill.fpa_rate) == tuple(None if v is None else Decimal(v) for v in kept)
