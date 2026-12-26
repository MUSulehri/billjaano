"""The tariff here is MADE UP, with round numbers, to test the logic only."""
from decimal import Decimal

import pytest

from calculator import TariffNotConfigured, calculate, load_tariff, tariff_for
from escalate import input_reasons, result_reasons
from explain import unsupported_numbers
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
    with pytest.raises(TariffNotConfigured):
        calculate(make_bill(units=201), FAKE)


def test_unfilled_tariff_refuses_to_calculate():
    with pytest.raises(TariffNotConfigured):
        calculate(make_bill(), load_tariff("tariffs/2026.yaml"))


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


def test_unfilled_tariff_file_is_never_picked():
    with pytest.raises(TariffNotConfigured):
        tariff_for("2026-01", "tariffs")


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
    # June: 39.15 (derived, not yet read from an SRO) less the 1.71 subsidy; both QTAs ran in June.
    assert june * Decimal("37.44") + july * july_rate == Decimal("37.55")
    assert round(june * (july_qta + Decimal("-1.9004")) + july * july_qta, 4) == Decimal("-3.0741")


def test_july_2025_file_refuses_until_every_rate_is_sourced():
    bill = make_bill(billing_month="2025-07", protected=False, units=311)
    with pytest.raises(TariffNotConfigured, match="fc_surcharge_rate"):
        calculate(bill, tariff_for("2025-07", "tariffs"))
