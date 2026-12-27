"""The tariff here is MADE UP, with round numbers, to test the logic only."""
import io
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PIL import Image

import explain
import extract
import llm
from calculator import (TariffNotConfigured, calculate, check_history, fill_protected, judge_protected,
                        month_after, month_before, tariff_for)
from escalate import input_reasons, result_reasons
from explain import RULES, unsupported_numbers, usable_rules
from extract import parse_bill
from schema import Bill

FAKE = {
    "effective_from": "2000-01", "effective_to": None, "fixed_charge_basis": "per_kw",
    "slabs": {
        "protected": [{"up_to": 100, "rate": 10, "fixed": 100}, {"up_to": 200, "rate": 20, "fixed": 200}],
        "unprotected": [{"up_to": 100, "rate": 30, "fixed": 300}, {"up_to": None, "rate": 40, "fixed": 400}],
    },
    "adjustments": {"2000-02": {"fca_rate": 1, "qta_rate": -1}},
    "duty": {"percent": 10, "base": ["energy"]},
    "gst": {"percent": 10, "base": ["energy", "duty"]},
    "tv_fee": 35, "fc_surcharge_rate": 0,
}


def make_bill(**changes):
    data = dict(company="LESCO", billing_month="2000-02", tariff_code="A-1a", protected=True,
                sanctioned_load_kw=1, units=150, fca_units=100, total_payable="2626")
    data.update(changes)
    return Bill(**data)


def test_protected_is_priced_block_by_block():
    result = calculate(make_bill(), FAKE)
    assert result["lines"]["energy"] == Decimal("2000.00")   # 100*10 + 50*20
    assert result["total"] == Decimal("2626.00")


def test_unprotected_pays_one_rate_on_all_units():
    result = calculate(make_bill(protected=False), FAKE)
    assert result["lines"]["energy"] == Decimal("6000.00")   # 150*40


@pytest.mark.parametrize("units,energy", [(100, "1000.00"), (101, "1020.00"), (0, "0.00")])
def test_slab_boundaries(units, energy):
    assert calculate(make_bill(units=units), FAKE)["lines"]["energy"] == Decimal(energy)


def test_units_beyond_protected_slabs_are_refused():
    with pytest.raises(TariffNotConfigured, match="Check the protected answer"):
        calculate(make_bill(units=201), FAKE)


def test_unfilled_tariff_refuses_to_calculate():
    with pytest.raises(TariffNotConfigured):
        calculate(make_bill(), {**FAKE, "fc_surcharge_rate": None})


def write_tariff(folder, name, start, end):
    (folder / name).write_text(f'effective_from: "{start}"\neffective_to: {end}\n', encoding="utf-8")


def test_tariff_file_is_picked_by_billing_month(tmp_path):
    write_tariff(tmp_path, "a.yaml", "2000-01", '"2000-06"')
    write_tariff(tmp_path, "b.yaml", "2000-07", "null")
    assert tariff_for("2000-06", tmp_path)["effective_from"] == "2000-01"
    assert tariff_for("2000-07", tmp_path)["effective_from"] == "2000-07"
    with pytest.raises(TariffNotConfigured, match="No tariff file"):
        tariff_for("1999-12", tmp_path)


def test_overlapping_tariff_files_are_refused(tmp_path):
    write_tariff(tmp_path, "a.yaml", "2000-01", "null")
    write_tariff(tmp_path, "b.yaml", "2000-07", "null")
    with pytest.raises(TariffNotConfigured, match="More than one"):
        tariff_for("2000-08", tmp_path)


@pytest.mark.parametrize("month", ["2026-01", "2026-02", "2027-01"])
def test_months_without_official_rates_are_refused(month):
    with pytest.raises(TariffNotConfigured):
        tariff_for(month, "tariffs")


def test_total_gap_is_referred():
    bill = make_bill(total_payable="2316")
    assert result_reasons(bill, calculate(bill, FAKE)) == ["Rs -310.00 of the total is unverified"]


def test_matching_total_is_not_referred():
    bill = make_bill(total_payable="2626")
    assert input_reasons(bill) == []
    assert result_reasons(bill, calculate(bill, FAKE)) == []


@pytest.mark.parametrize("changes", [
    {"arrears": 50}, {"solar_net_metering": True}, {"pro_rata": True}, {"company": "K-Electric"},
    {"tariff_code": "A-2"}, {"previous_reading": 0, "present_reading": 10}, {"units": None},
])
def test_hard_cases_are_referred(changes):
    assert input_reasons(make_bill(**changes))


@pytest.mark.parametrize("company", ["KE", "K-Electric", "K-Electric Limited", "K. ELECTRIC LTD.", "KE Ltd"])
def test_every_k_electric_name_is_referred(company):
    assert input_reasons(make_bill(company=company)) == ["K-Electric bills are not supported yet"]


@pytest.mark.parametrize("company", ["GEPCO", "GUJRANWALA ELECTRIC POWER COMPANY", "SUKKUR ELECTRIC POWER COMPANY"])
def test_other_company_names_are_accepted(company):
    assert input_reasons(make_bill(company=company)) == []


def test_new_figures_in_a_reply_are_caught():
    assert unsupported_numbers("You used 150 units, Rs 2,905.", "150 2905.00") == set()
    assert unsupported_numbers("Pay Rs 999.", "150 2905.00") == {Decimal("999")}


def test_model_output_is_parsed():
    bill = parse_bill('```json\n{"units": 150, "arrears": null, "pro_rata": null, "printed": null}\n```')
    assert bill.units == 150 and bill.arrears == 0 and bill.pro_rata is False


@pytest.mark.parametrize("rate,exempt", [
    ("NA%", True), ("NA", True), ("n/a %", True), ("1.5%", False), (1.5, False), ("", False), (None, False),
])
def test_duty_exemption_comes_from_the_printed_rate(rate, exempt):
    # The model once called a 1.5% bill exempt because the duty amount was blank.
    assert parse_bill(json.dumps({"duty_rate": rate, "duty_exempt": True})).duty_exempt is exempt


@pytest.mark.parametrize("replies,units", [
    (['{"units": 50}'], 50),
    (['{"units": 50, "history": [{"month": "2017-01"', '{"units": 50}'], 50),   # cut off, then fine
    (['{"units": "a lot"}', '{"units": 50}'], 50),
])
def test_a_broken_reading_gets_one_more_try(monkeypatch, replies, units):
    left = list(replies)
    monkeypatch.setattr(extract, "chat", lambda messages, max_tokens: left.pop(0))
    assert extract.extract_bill(b"").units == units
    assert left == []


def test_an_unreadable_photo_gives_a_clear_message(monkeypatch):
    monkeypatch.setattr(extract, "chat", lambda messages, max_tokens: '{"units": 50, "history": [')
    with pytest.raises(ValueError, match="not clear enough"):
        extract.extract_bill(b"")


def photo(width):
    file = io.BytesIO()
    Image.new("RGB", (width, 600)).save(file, "PNG")
    return file.getvalue()


def test_small_photos_are_never_sent_to_the_model(monkeypatch):
    monkeypatch.setattr(extract, "chat", lambda *args, **kwargs: pytest.fail("the model was called"))
    with pytest.raises(ValueError, match="too small"):
        extract.extract_bill(photo(408))


def test_small_photos_are_noticed():
    assert extract.is_small(photo(408)) and not extract.is_small(photo(1000))
    assert not extract.is_small(b"not a photo")


def shifted_bill(**printed):
    """A real MEPCO bill whose values were printed one row above their labels."""
    return june_bill(units=639, previous_reading=25725, present_reading=26364, fca_units=209,
                     total_payable="39903", printed=printed)


def test_charges_read_from_the_wrong_rows_are_caught():
    misread = shifted_bill(energy="26742.15", fixed="2026", surcharge="223.91", fca="2063.97", fca_taxes="1",
                           duty="404.49", gst="2784", tv_fee="5663")
    assert any("differ from the total by Rs -5.52" in reason for reason in input_reasons(misread))
    correct = shifted_bill(energy="26742.15", fixed="2025", surcharge="2063.97", fca="-2.13", fca_taxes="-1.03",
                           qta="223.91", duty="404.49", gst="5663", income_tax="2784")
    assert input_reasons(correct) == []


MEPCO_CHARGES = dict(energy="26742.15", fixed="2025", surcharge="2063.97", fca="-2.13", fca_taxes="-1.03",
                     qta="223.91", duty="404.49", gst="5663", income_tax="2784")


def mepco_bill(**printed):
    return shifted_bill(**{**MEPCO_CHARGES, **printed}).model_copy(update={
        "company": "MULTAN ELECTRIC POWER COMPANY", "billing_month": "2026-05",
        "sanctioned_load_kw": Decimal("3"), "duty_exempt": False})


def test_real_mepco_bill_reconciles_with_the_2026_rates():
    bill = mepco_bill()
    result = calculate(bill, tariff_for("2026-05", "tariffs"))
    assert input_reasons(bill) == []
    assert result_reasons(bill, result) == []
    assert abs(result["lines"]["income_tax"] - 2784) <= 1
    assert "Rs 675 for each kW of sanctioned load, which is 3 kW. Up to 500 units it is Rs 500 per kW." in result["fixed_note"]
    june = calculate(june_bill(), tariff_for("2025-06", "tariffs"))
    assert june["fixed_note"] == "Fixed charge: Rs 200 for the connection. Up to 300 units it is Rs 0."


def test_income_tax_is_added_only_when_the_bill_charges_it():
    """Active taxpayers do not pay it, and the app cannot check who is one."""
    tariff = tariff_for("2026-05", "tariffs")
    assert "income_tax" not in calculate(mepco_bill(income_tax=None), tariff)["lines"]


@pytest.mark.parametrize("limit,tax", [("2626", "262.60"), ("2626.01", "0.00")])
def test_income_tax_starts_at_the_official_amount(limit, tax):
    tariff = {**FAKE, "income_tax": {"percent": 10, "from_amount": limit}}
    bill = make_bill(printed={"income_tax": "262.60"})
    assert calculate(bill, tariff)["lines"]["income_tax"] == Decimal(tax)
    with pytest.raises(TariffNotConfigured, match="income_tax"):
        calculate(bill, FAKE)


def december_bill(**changes):
    """Made-up usage with the official December 2026 rates."""
    return make_bill(**{**dict(billing_month="2026-12", protected=False, sanctioned_load_kw=2, units=250,
                               fca_units=None), **changes})


def test_december_2026_fuel_charge_uses_this_months_units():
    result = calculate(december_bill(), tariff_for("2026-12", "tariffs"))
    assert result["lines"]["fixed"] == Decimal("700.00")       # 350 * 2 kW
    assert result["lines"]["fca"] == Decimal("715.00")         # 250 * 2.86
    assert result["lines"]["fca_taxes"] == Decimal("141.36")   # duty 1.5%, then GST 18%
    assert result["total"] == Decimal("12903.94")
    assert "this month's units" in result["fca_note"]


def test_earlier_months_still_need_the_fuel_units():
    with pytest.raises(ValueError, match="fca_units"):
        calculate(december_bill(billing_month="2026-11"), tariff_for("2026-11", "tariffs"))


@pytest.mark.parametrize("changes,missing", [
    ({"company": "PESCO"}, "duty percent"),
    ({"protected": True, "units": 150}, "fc_surcharge_rate"),
])
def test_2026_file_refuses_where_a_rate_is_not_sourced(changes, missing):
    with pytest.raises(TariffNotConfigured, match=missing):
        calculate(december_bill(**changes), tariff_for("2026-12", "tariffs"))


def test_model_does_not_decide_protected():
    assert parse_bill('{"units": 339, "protected": true}').protected is None


# Rates read off one real GEPCO bill for July 2025, with personal details left out.
# They are for this test only, not an official tariff.
JULY_2025 = {
    "effective_from": "2025-07", "effective_to": "2025-07", "fixed_charge_basis": "per_connection",
    "slabs": {"unprotected": [{"up_to": 400, "rate": "37.55", "fixed": 200}]},
    "adjustments": {"2025-07": {"fca_rate": "-0.4952", "qta_rate": "-3.0741"}},
    "fc_surcharge_rate": "3.23",
    "duty": {"percent": "1.5", "base": ["energy", "qta"]},
    "gst": {"percent": 18, "base": ["energy", "fixed", "surcharge", "qta", "duty"]},
    "tv_fee": 0,
}


def test_real_gepco_bill_reconciles():
    bill = Bill(company="GEPCO", billing_month="2025-07", tariff_code="A-1a(01)", protected=False,
                sanctioned_load_kw=2, previous_reading=863, present_reading=1174, units=311,
                fca_units=267, total_payable="14105",
                printed={"energy": "11678", "fixed": "200", "surcharge": "1004.53", "fca": "-132.22",
                         "qta": "-956.05", "duty": "161", "gst": "2176", "fca_taxes": "-25.98",
                         "tv_fee": "0"})
    assert input_reasons(bill) == []
    assert result_reasons(bill, calculate(bill, JULY_2025)) == []


def test_real_gepco_bill_uses_blended_rates():
    """Its rates are 80% June and 20% July, so it is a pro-rata bill, not a plain July one."""
    june, july = Decimal("0.8"), Decimal("0.2")
    official = tariff_for("2025-07", "tariffs")
    july_rate = Decimal(official["slabs"]["unprotected"][3]["rate"])
    july_qta = Decimal(official["adjustments"]["2025-07"]["qta_rate"])
    june_rate = Decimal(tariff_for("2025-06", "tariffs")["slabs"]["unprotected"][3]["rate"])
    # Both quarterly adjustments ran in June.
    assert june * june_rate + july * july_rate == Decimal("37.55")
    assert round(june * (july_qta + Decimal("-1.9004")) + july * july_qta, 4) == Decimal("-3.0741")


def test_july_2025_file_refuses_until_every_rate_is_sourced():
    bill = make_bill(billing_month="2025-07", protected=False, units=311)
    with pytest.raises(TariffNotConfigured, match="fc_surcharge_rate"):
        calculate(bill, tariff_for("2025-07", "tariffs"))


def june_bill(**changes):
    """Charges from one real FESCO bill for June 2025, with personal details left out."""
    data = dict(company="FESCO", billing_month="2025-06", tariff_code="A-1a(01)", protected=False,
                sanctioned_load_kw=1, previous_reading=7681, present_reading=8020, units=339,
                fca_units=200, total_payable="14983", duty_exempt=True,
                printed={"energy": "12692", "fixed": "200", "surcharge": "1094.97", "fca": "-118.98",
                         "qta": "-1170.98", "duty": "0", "gst": "2307", "fca_taxes": "-21", "tv_fee": "0"})
    data.update(changes)
    return Bill(**data)


def test_real_fesco_bill_reconciles_with_the_official_tariff_file():
    bill = june_bill()
    result = calculate(bill, tariff_for("2025-06", "tariffs"))
    assert result["lines"]["fca"] == Decimal("-118.98")   # 200 * 0.9306 - 339 * 0.90
    assert input_reasons(bill) == []
    assert result_reasons(bill, result) == []


@pytest.mark.parametrize("changes,missing", [
    ({"duty_exempt": False}, "duty percent"),
    ({"printed": {}}, "tv_fee"),
    ({"protected": True, "units": 150}, "fc_surcharge_rate"),
])
def test_june_file_refuses_where_a_rate_is_not_sourced(changes, missing):
    with pytest.raises(TariffNotConfigured, match=missing):
        calculate(june_bill(**changes), tariff_for("2025-06", "tariffs"))


def test_retained_adjustment_is_not_given_to_protected_homes():
    tariff = {**FAKE, "adjustments": {"2000-02": {"fca_rate": 1, "retained_fca_rate": -2, "qta_rate": -1}}}
    assert calculate(make_bill(), tariff)["lines"]["fca"] == Decimal("100.00")
    assert calculate(make_bill(protected=False), tariff)["lines"]["fca"] == Decimal("-200.00")


def test_duty_exempt_bill_pays_no_duty():
    lines = calculate(make_bill(duty_exempt=True), FAKE)["lines"]
    assert lines["duty"] == 0 and lines["gst"] == Decimal("200.00")


@pytest.mark.parametrize("units,energy,expected", [
    (339, None, False),        # above the protected limit, whatever the charge
    (200, "2490", None),       # 200 * 12.45 is not how protected homes are priced
    (200, "2243", True),       # 100 * 9.98 + 100 * 12.45
    (200, "5672", False),      # 200 * 28.36
    (150, "9999", None),       # matches neither
    (150, None, None),
    (0, "0", None),            # both rates give 0
    (None, "2243", None),
])
def test_app_judges_protected_from_the_bill(units, energy, expected):
    bill = june_bill(protected=None, units=units, printed={"energy": energy})
    assert judge_protected(bill, tariff_for("2025-06", "tariffs"))[0] is expected


def test_agents_answer_is_never_overruled():
    assert fill_protected(june_bill(protected=True), "tariffs") == (june_bill(protected=True), None)


def test_protected_stays_blank_without_a_tariff():
    bill, reason = fill_protected(june_bill(protected=None, billing_month="1999-01"), "tariffs")
    assert bill.protected is None and "No tariff file" in reason


def june_change(**changes):
    return calculate(june_bill(**changes), tariff_for("2025-06", "tariffs"))["change_note"]


def test_change_from_last_month_is_worked_out_in_code():
    assert june_change(previous_units=149, previous_total="1475") == (
        "Units: 149 last month, 339 this month, 190 more. "
        "This month is above 300 units, so every unit is charged at Rs 37.44. "
        "Bill in Rs: 1475 last month, 14983 this month, 13508 more.")
    assert june_change(previous_units=400) == "Units: 400 last month, 339 this month, 61 less."
    assert june_change(previous_units=339) == "Units: 339, the same as last month."
    assert june_change() == ""


def test_adjustments_say_which_way_they_went():
    note = calculate(june_bill(), tariff_for("2025-06", "tariffs"))["adjustment_note"]
    assert note == ("The fuel adjustment lowered this bill by Rs 118.98. "
                    "The quarterly adjustment lowered this bill by Rs 1170.97. "
                    "The total of these two adjustments lowered this bill by Rs 1289.95.")
    assert "fuel adjustment raised this bill by Rs 100.00" in calculate(make_bill(), FAKE)["adjustment_note"]


@pytest.mark.parametrize("bill_month,row_month,kept", [
    ("2025-06", "2025-05", 149), ("2025-01", "2024-12", 149), ("2025-06", "2025-04", None),
])
def test_last_month_comes_from_the_history_row_before(bill_month, row_month, kept):
    text = json.dumps({"billing_month": bill_month, "previous_units": 777,
                       "history": [{"month": row_month, "units": 149, "bill": 1475}]})
    assert parse_bill(text).previous_units == kept


def test_bad_history_rows_do_not_lose_the_bill():
    rows = [{"month": "2025-05", "units": 10}, {"month": "May25", "units": 5}, {"month": "2025-04", "units": "EX 9"},
            {"month": "2025-03", "units": 7, "bill": None}, {"month": "2025-05", "units": 99}, "junk"]
    bill = parse_bill(json.dumps({"units": 5, "history": rows}))
    assert [(row.month, row.units) for row in bill.history] == [("2025-03", 7), ("2025-05", 10)]
    assert parse_bill('{"units": 5, "history": null}').history == []


def history(**months):
    return [{"month": month[1:].replace("_", "-"), "units": units} for month, units in months.items()]


def test_months_are_compared_in_code():
    tariff = tariff_for("2025-06", "tariffs")
    rows = history(m2024_06=180, m2025_03=90, m2025_04=210, m2025_05=151)
    note = calculate(june_bill(history=rows), tariff)["history_note"]
    assert "Highest usage: this month, June 2025, with 339 units." in note
    assert "Highest before this month: April 2025 with 210 units." in note
    assert "Lowest before this month: March 2025 with 90 units." in note
    assert "Average of the 4 earlier months: 158 units. This month is 181 above that average." in note
    assert "Same month last year, June 2024: 180 units. This month is 159 more than that month." in note
    note = calculate(june_bill(history=history(m2025_04=400, m2025_05=400)), tariff)["history_note"]
    assert "Highest usage: April 2025 and May 2025 with 400 units." in note
    assert "Highest before" not in note
    assert calculate(june_bill(), tariff)["history_note"] == ""


REVIEW = explain.review


@pytest.fixture(autouse=True)
def reviewer_passes(monkeypatch):
    """The reviewer has its own tests, so elsewhere it lets every reply through."""
    monkeypatch.setattr(explain, "review", lambda *_: "")


@pytest.mark.parametrize("answers,expected", [
    (["You used 339 units.", "PASS"], "You used 339 units."),
    (["It is high.", "FAIL: no reason given", "You used 339 units.", "**PASS**"], "You used 339 units."),
    (["It is high.", "FAIL: no reason given", "Very high.", "FAIL: same"], explain.FALLBACK),
    (["It is high.", "", "Very high.", "It does not PASS"], explain.FALLBACK),       # only a clear pass counts
    (["Pay Rs 77777.", "You used 339 units.", "PASS"], "You used 339 units."),       # the code checks come first
])
def test_every_reply_is_reviewed_before_it_is_shown(monkeypatch, answers, expected):
    left, seen = ["BILL", *answers], []
    monkeypatch.setattr(explain, "review", REVIEW)
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: seen.append(messages[-1]["content"]) or left.pop(0))
    bill = june_bill()
    assert explain.explain("Why?", bill, calculate(bill, tariff_for("2025-06", "tariffs"))) == expected
    assert left == []
    assert "QUESTION:\nWhy?" in seen[-1] and "REPLY:\n" in seen[-1] and "37.44" in seen[-1]


RULE = {"topic": "Paying in instalments", "also": ["qist"], "text": "A company may allow instalments. The markup is 14 percent.",
        "page": 50, "document": {"title": "Service Manual", "url": "https://example.org/a(1).pdf"}}
SHOWN = "Service Manual, [page 50](<https://example.org/a(1).pdf#page=50>)"


@pytest.mark.parametrize("answers,expected", [
    (["You can ask the company [R1]."], f"You can ask the company.\n\nSource: {SHOWN}"),
    (["Yes [R1]. The markup is 14 percent [R1]."], f"Yes. The markup is 14 percent.\n\nSource: {SHOWN}"),
    (["You used 339 units."], "You used 339 units."),                                 # nothing cited, nothing shown
    (["Yes [R4].", "Yes [R1]."], f"Yes.\n\nSource: {SHOWN}"),                         # a rule that was not found
    (["Yes [R1, R4].", "Yes [R9]."], explain.FALLBACK),
    (["It takes 3 days [R1].", "It takes 4 days [R1]."], explain.FALLBACK),
    (["Use fewer units [saving_note]."], "Use fewer units."),                         # an internal name
])
def test_only_rules_that_were_found_can_be_cited(monkeypatch, answers, expected):
    left, seen = ["BILL", *answers], []
    monkeypatch.setattr(explain, "find_clauses", lambda *_: [RULE])
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: seen.append(str(messages)) or left.pop(0))
    bill = june_bill().model_copy(update={"previous_reading": None, "present_reading": None, "fca_units": None})
    result = {"slab_note": "All 339 units"}
    assert explain.explain("Can I pay in parts?", bill, result) == expected
    assert left == [] and "[R1] Paying in instalments (customers may say: qist): A company may allow" in seen[1]


@pytest.mark.parametrize("reply,wrong", [
    ("The customer\u2019s name is not on the Active Taxpayers' List, so the tax applies.", True),
    ("You are on the Active Taxpayers' List.", True),
    ("Aap ka naam Active Taxpayers List mein nahi hai.", True),
    ("It is not charged if your name is on the Active Taxpayers' List.", False),
    ("Agar aap ka naam Active Taxpayers List mein hai to yeh tax nahi lagta.", False),
    ("A person can check whether you are on the Active Taxpayers' List.", False),
])
def test_a_bill_does_not_show_who_is_on_the_taxpayers_list(reply, wrong):
    assert explain.claims_taxpayer_status(reply) is wrong


def test_flags_nobody_set_are_not_shown_as_facts(monkeypatch):
    left, seen = ["BILL", "You used 339 units."], []
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: seen.append(str(messages)) or left.pop(0))
    explain.explain("Why?", june_bill(), {})
    assert "pro_rata" not in seen[1] and "solar_net" not in seen[1]


@pytest.mark.parametrize("reply,wrong", [
    ("Iska koi zikr CONTEXT mein nahi hai.", True), ("See slab_note.", True), ("The RULES do not say.", True),
    ("The rules do not say, so a person needs to check.", False),
])
def test_internal_words_do_not_reach_the_customer(reply, wrong):
    assert bool(explain.problems(reply, "", "Why?")) is wrong


@pytest.mark.parametrize("reply,wrong", [
    ("The fixed charge is Rs 675 per kW. It does not depend on the number of units used or any slab.", True),
    ("The fixed charge applies regardless of usage.", True),
    ("Fixed charge sanctioned load par depend karta hai, na ke usage par.", True),
    ("Fixed charge Rs 2025 laga, chahe usage kam ho ya zyada.", True),
    ("Fixed charge sanctioned load aur slab par depend karta hai.", False),
    ("The fixed charge depends on the slab reached. Up to 500 units it is Rs 500 per kW.", False),
    ("The fuel adjustment is not based on this month's units.", False),
])
def test_the_fixed_charge_is_never_called_the_same_for_all_usage(reply, wrong):
    assert explain.misstates_fixed_charge(reply) is wrong


@pytest.mark.parametrize("reply,wrong", [
    ("This is allowed under the pro-rata rule.", True),
    ("The late reading moved you to a higher slab, which is allowed under the pro-rata rule.", True),
    ("Moving to a higher slab due to late reading is not what the rule allows.", True),
    ("The reading was late, so the units were scaled back to a normal month.", True),
    ("If the reading was late, the units are scaled back to a normal month. A person can check.", False),
    ("A person can check whether this is allowed.", False),
    ("The company may allow instalments.", False),
])
def test_replies_do_not_judge_what_the_company_did(reply, wrong):
    assert explain.judges_the_company(reply) is wrong
    assert bool(explain.problems(reply, "", "Is that allowed?")) is wrong


def test_the_slab_rule_is_offered_even_if_the_search_misses_it(monkeypatch):
    slab = {**RULE, "id": "slab-benefit", "topic": "Slab pricing", "text": "Unprotected homes pay one rate on all units."}
    monkeypatch.setattr(explain, "find_clauses", lambda *_: [RULE])
    monkeypatch.setattr(explain, "load_clauses", lambda include_unchecked=False: [RULE, slab])

    def shown(reasons=None):
        left, seen = ["BILL", "One rate applies.", "PASS"], []
        monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: seen.append(str(messages)) or left.pop(0))
        explain.explain("Why is it so high?", june_bill(), {} if reasons else {"slab_note": "All 339 units"}, reasons=reasons)
        return "Slab pricing" in seen[1]

    assert shown() and not shown(["Pro-rata bill"])
    assert explain.with_slab_rule([slab], june_bill()) == [slab]


def test_rule_numbers_do_not_make_other_figures_look_supported():
    assert explain.problems("It takes 7 days [R1].", "[R7] A rule.", "Why?", rules=7)
    assert not explain.problems("It is a rule [R7].", "[R7] A rule.", "Why?", rules=7)


def test_pages_of_one_document_are_listed_together():
    other = {"document": {"title": "Act", "url": "https://example.org/act"}}
    line = explain.sources([RULE, {**RULE, "page": 41}, RULE, other])
    assert line.count("Service Manual") == 1 and line.index("page 41") < line.index("page 50")
    assert line.endswith(" · [Act](<https://example.org/act>)")


@pytest.mark.parametrize("waiting,shown", [([RULE], True), ([], False)])
def test_older_rules_stay_until_every_clause_is_checked(monkeypatch, waiting, shown):
    left, seen = ["BILL", "GST is a tax."], []
    monkeypatch.setattr(explain, "find_clauses", lambda *_: [RULE])
    monkeypatch.setattr(explain, "load_clauses", lambda include_unchecked=False: [RULE] + waiting * include_unchecked)
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: seen.append(str(messages)) or left.pop(0))
    explain.explain("What is GST?", june_bill(), {})
    assert "[R1] Paying in instalments" in seen[1]
    assert ("GST: a federal sales tax" in seen[1]) is shown


def test_sources_are_not_passed_on_as_chat(monkeypatch):
    seen = []
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: seen.append(messages[-1]["content"]) or "Why?")
    explain.standalone("why?", [("Can I pay in parts?", f"Yes.\n\nSource: {SHOWN}")])
    assert "Helpdesk: Yes." in seen[0] and "example.org" not in seen[0]


@pytest.mark.parametrize("down,tried", [
    (["reranked"], ["reranked", "both"]), (["reranked", "both"], ["reranked", "both", "keywords"]),
])
def test_a_simpler_search_is_used_when_a_service_is_down(monkeypatch, down, tried):
    methods = []

    def search(question, month, company, clauses, method):
        methods.append(method)
        if method in down:
            raise RuntimeError("busy")
        return [(RULE, 1.0)]

    monkeypatch.setattr(explain, "load_clauses", lambda include_unchecked=False: [RULE])
    monkeypatch.setattr(explain, "search", search)
    assert explain.find_clauses("Can I pay in parts?", june_bill()) == [RULE]
    assert methods == tried


def test_rules_that_models_misuse_are_shown_only_when_asked():
    slab = {"topic": "Slab pricing", "text": "Unprotected homes pay one rate. Only protected homes keep a cheaper block."}
    clauses = [slab, {"topic": "Protected customers", "text": "Up to 200 units."}, {"topic": "Fixed charge", "text": "Per kW."}, RULE]
    kept = explain.allowed_clauses(clauses, "Why is my bill high?")
    assert [c["topic"] for c in kept] == ["Slab pricing", "Paying in instalments"]
    assert kept[0]["text"] == "Unprotected homes pay one rate."
    assert explain.allowed_clauses(clauses, "What is the fixed charge for protected homes?") == clauses


@pytest.mark.parametrize("replies,expected", [
    (["You used 339 units."], "You used 339 units."),
    (["Pay Rs 77777.", "You used 339 units."], "You used 339 units."),
    (["Pay Rs 77777.", "Pay Rs 88888."], explain.FALLBACK),
    (["You lost protected rates.", "You used 339 units."], "You used 339 units."),
    (["You lost protected rates.", "Get protected rates."], explain.FALLBACK),
    (["You are unprotected."], "You are unprotected."),
])
def test_a_reply_with_a_problem_gets_one_more_try(monkeypatch, replies, expected):
    left = ["BILL", *replies]
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: left.pop(0))
    bill = june_bill()
    assert explain.explain("Why?", bill, calculate(bill, tariff_for("2025-06", "tariffs"))) == expected
    assert left == []


def test_coming_months_are_compared_with_last_year():
    tariff = tariff_for("2025-06", "tariffs")
    note = calculate(june_bill(history=history(m2024_07=150, m2024_08=213, m2025_05=149)), tariff)["history_note"]
    assert "The coming months, one year ago: July 2024 150 units, August 2024 213 units." in note
    assert "could not be read" not in note
    note = calculate(june_bill(history=history(m2025_04=200)), tariff)["history_note"]
    assert "The units for last month, May 2025, could not be read clearly." in note
    assert "Two months ago, April 2025: 200 units. This month is 139 more than that month." in note
    assert "coming months" not in note


@pytest.mark.parametrize("month,after", [("2025-11", "2025-12"), ("2025-12", "2026-01")])
def test_month_after_crosses_the_year(month, after):
    assert month_after(month) == after and month_before(after) == month


def past(units, bill, month="2026-04"):
    return {"month": month, "units": units, "bill": bill}


@pytest.mark.parametrize("units,bill,kept", [
    (23, "11577", False),     # a real misreading: a table line hid the last digit
    (231, "11577", True), (119, "11638", True), (0, "75", True), (5, "1400", True), (20, None, True),
])
def test_months_with_a_lost_digit_are_left_out(units, bill, kept):
    checked, months = check_history(Bill(billing_month="2026-05", history=[past(units, bill)], previous_units=23))
    assert months == ([] if kept else ["2026-04"])
    assert checked.previous_units == (units if kept else None)


def referred_reply(monkeypatch, bill, *replies):
    """Return the reply for a referred bill and everything the model was shown."""
    left, seen = ["BILL", *replies], []
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: seen.append(str(messages)) or left.pop(0))
    result = calculate(bill, tariff_for("2026-05", "tariffs"))
    return explain.explain("Why?", bill, result, reasons=input_reasons(bill)), seen[1]


def test_a_misread_bill_is_discussed_without_its_doubtful_charges(monkeypatch):
    reply, shown = referred_reply(monkeypatch, mepco_bill(gst="2784", tv_fee="5663"), "You used 639 units.")
    assert reply == "You used 639 units.\n\n" + explain.NOT_VERIFIED["English"]
    assert "5663" not in shown and "41.85" in shown and "NOT been verified" in shown


def test_a_doubtful_charge_in_a_reply_is_refused(monkeypatch):
    bill = mepco_bill(gst="2784", tv_fee="5663")
    assert referred_reply(monkeypatch, bill, "TV fee is Rs 5663.", "It is Rs 5663.")[0] == explain.FALLBACK


def test_an_unsupported_bill_is_discussed_without_a_calculation(monkeypatch):
    bill = mepco_bill().model_copy(update={"pro_rata": True})
    facts = explain.unverified_facts(bill, None, input_reasons(bill))
    assert facts["bill_as_read"]["printed"]["energy"] == "26742.15"
    assert "slab_note" not in facts and facts["why_not_verified"] == ["Pro-rata bill"]


def test_a_follow_up_is_completed_before_it_is_sorted(monkeypatch):
    left, seen = ["Why is my bill high?", "BILL", "You used 339 units."], []
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: seen.append(messages[-1]["content"]) or left.pop(0))
    bill = june_bill()
    earlier = [("Is my bill high?", "Yes.\n\n" + explain.NOT_VERIFIED["English"])]
    reply = explain.explain("why?", bill, calculate(bill, tariff_for("2025-06", "tariffs")), earlier=earlier)
    assert reply == "You used 339 units."
    assert seen[0].endswith("LANGUAGE: English")
    assert "Is my bill high?" in seen[0] and "not been verified" not in seen[0]
    assert seen[1] == "Why is my bill high?" and "QUESTION:\nWhy is my bill high?" in seen[2]


@pytest.mark.parametrize("message,polite", [
    ("Thanks!", True), ("ok thank you so much", True), ("shukriya", True), ("Thanks, but why is it so high?", False),
])
def test_thanks_gets_a_polite_reply_without_the_model(message, polite):
    assert (explain.THANKS.fullmatch(message) is not None) is polite


@pytest.mark.parametrize("codes,answer,waits", [
    ([], "Hello", []), ([429, 503], "Hello", [3, 6]), ([429] * 4, llm.BUSY, [3, 6, 12]), ([401], "refused", []),
])
def test_a_busy_service_is_tried_again(monkeypatch, codes, answer, waits):
    class Refused(Exception):
        def __init__(self, code):
            super().__init__("refused")
            self.response = SimpleNamespace(status_code=code)

    class Client:
        def __init__(self, **_):
            pass

        def chat_completion(self, **_):
            if codes:
                raise Refused(codes.pop(0))
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Hello"))])

    codes, waited = list(codes), []
    monkeypatch.setattr(llm, "InferenceClient", Client)
    monkeypatch.setattr(llm, "HfHubHTTPError", Refused)
    monkeypatch.setattr(llm.time, "sleep", waited.append)
    monkeypatch.setenv("HF_MODEL", "model")
    monkeypatch.setenv("HF_TOKEN", "token")
    try:
        reply = llm.chat([])
    except Exception as error:
        reply = str(error)
    assert reply == answer and waited == waits


def test_adjustments_on_a_referred_bill_come_from_code():
    misread = mepco_bill(gst="2784", tv_fee="5663")
    result = calculate(misread, tariff_for("2026-05", "tariffs"))
    facts = explain.unverified_facts(misread, result, input_reasons(misread))
    assert "adjustments raised this bill by Rs 221.78" in facts["adjustment_note"]
    assert facts["why_not_verified"] == ["Some charges could not be read clearly."]
    printed = explain.unverified_facts(june_bill(pro_rata=True), None, ["Pro-rata bill"])
    assert "quarterly adjustment lowered this bill by Rs 1170.98" in printed["adjustment_note"]


@pytest.mark.parametrize("question,topics", [
    ("Why is my bill high?", ("fixed charge", "income tax")), ("Fixed charges kyun?", ("income tax",)),
    ("Income tax kyun laga?", ("fixed charge",)),
])
def test_some_facts_are_shown_only_when_asked(question, topics):
    assert explain.left_out(question) == topics


def test_saving_note_uses_the_lower_official_rates():
    tariff = tariff_for("2025-06", "tariffs")
    note = calculate(june_bill(), tariff)["saving_note"]
    assert "up to 200 units, Rs 28.36 per unit; up to 300 units, Rs 32.55 per unit" in note
    assert "5672" not in note   # an energy charge alone was being quoted as a whole bill
    assert calculate(june_bill(units=90), tariff)["saving_note"] == ""      # already the lowest slab
    assert "up to 100 units, Rs 21.88 per unit." in calculate(june_bill(units=150), tariff)["saving_note"]
    assert calculate(make_bill(), FAKE)["saving_note"] == ""                # protected


def test_protected_rates_can_be_discussed_when_asked(monkeypatch):
    seen = []
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: seen.append(messages[1]["content"]) or "Protected rates need 6 months.")
    monkeypatch.setattr(explain, "topic_of", lambda question: "BILL")
    bill = june_bill()
    result = calculate(bill, tariff_for("2025-06", "tariffs"))
    assert explain.explain("Can I get protected rates?", bill, result) == "Protected rates need 6 months."
    assert "6 months in a row" in seen[0]


@pytest.mark.parametrize("question,language", [
    ("why my bill is so high?", "English"), ("how is present of usa?", "English"),
    ("Is my meter reading correct?", "English"), ("What is GST?", "English"),
    ("Mera bill itna zyada kyun aya hai?", "Roman Urdu"), ("Pak ka president kon ha?", "Roman Urdu"),
    ("Last date kya hai?", "Roman Urdu"), ("meray marks achay kyun nhi arhay?", "Roman Urdu"),
    ("AC chalane se bill barhta hai?", "Roman Urdu"), ("Qist par extra paisay lagenge?", "Roman Urdu"),
    ("Bill kab tak jama karwa sakta hun?", "Roman Urdu"), ("What is the par value of a unit on my bill?", "English"),
])
def test_question_language_is_found_in_code(question, language):
    assert explain.language_of(question) == language


@pytest.mark.parametrize("answers,expected", [
    (["OTHER"], explain.OFF_TOPIC["Roman Urdu"]),          # the bill is never sent
    (["mixed.", "Bill kam kaise karun?", "Kam units."], "Kam units.\n\n" + explain.OFF_TOPIC["Roman Urdu"]),
    (["BILL", "Kam units."], "Kam units."),
    (["???", "Kam units."], "Kam units."),                 # no clear label: treat as a bill question
    (["UNCLEAR"], explain.UNCLEAR["Roman Urdu"]),          # a joke is not answered as if it were serious
])
def test_questions_are_sorted_by_topic_first(monkeypatch, answers, expected):
    left = list(answers)
    monkeypatch.setattr(explain, "chat", lambda messages, max_tokens: left.pop(0))
    bill = june_bill()
    result = calculate(bill, tariff_for("2025-06", "tariffs"))
    assert explain.explain("Bill kam kaise karun aur mosam kya hai?", bill, result) == expected
    assert left == []


@pytest.mark.parametrize("reply,wrong", [
    ("Adjustments ne bill Rs 1289.95 kam kiya, lekin yeh agle bills par nahi lagenge.", True),
    ("Adjustments ne kam kiya hai, lekin woh aagay nahi lagay ga.", True),
    ("The FCA will not apply to future bills.", True),
    ("The adjustments lowered your bill by Rs 1289.95. Use fewer units next month.", False),
    ("Yeh rates is mahine ke hain, agle mahine alag ho sakte hain.", False),
    ("Fuel aur quarterly adjustments ne bill ko Rs 1289.95 kam kiya, lekin phir bhi bill zyada hai.", False),
])
def test_claims_about_later_adjustments_are_caught(reply, wrong):
    assert explain.predicts_adjustments(reply) is wrong


def test_guesses_about_later_adjustments_are_dropped_from_a_reply():
    reply = ("Use fewer units: up to 300 units the rate is Rs 32.55. Adjustments lowered this bill. "
             "Next month the adjustments may be different.")
    kept = explain.without_predictions(reply)
    assert kept == "Use fewer units: up to 300 units the rate is Rs 32.55. Adjustments lowered this bill."
    assert explain.without_predictions("Next month the QTA will end.") == ""
    assert explain.problems("", "", "Why?") == ["The reply is empty."]


def test_unfinished_rules_and_sources_are_hidden_from_the_model():
    rules = usable_rules(RULES.read_text(encoding="utf-8") + "\n- Meter rent: TODO\n")
    assert "Slab pricing" in rules
    assert not any(word in rules for word in ("TODO", "Source", "S.R.O.", "Meter rent"))
