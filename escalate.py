"""Decide when a person must handle the bill."""
import re
from decimal import Decimal

from schema import Bill

TOLERANCE = Decimal("1.00")
# Bills may print the short or the full company name.
K_ELECTRIC = re.compile(r"KE(LTD|LIMITED)?$|KESC|KELECTRIC|KARACHIELECTRIC")


def printed_gap(bill: Bill) -> Decimal | None:
    """Total payable minus the printed charges and arrears, or None if there is too little to add up."""
    if bill.printed.energy is None or bill.total_payable is None:
        return None
    charges = [amount for _, amount in bill.printed if amount is not None]
    return bill.total_payable - bill.arrears - sum(charges, Decimal("0"))


def input_reasons(bill: Bill, protected_note: str | None = None) -> list[str]:
    """protected_note says why fill_protected could not decide, which is clearer than "missing"."""
    reasons = []
    if bill.protected is None and protected_note:
        reasons.append(protected_note)
    required = ("company", "billing_month", "tariff_code", "sanctioned_load_kw",
                "units", "total_payable")   # calculate() asks for fca_units if the month needs it
    missing = [f for f in required if getattr(bill, f) is None]
    if bill.protected is None and not protected_note:
        missing.append("protected")
    if missing:
        reasons.append("Missing fields: " + ", ".join(missing))
    company = re.sub(r"[^A-Z]", "", (bill.company or "").upper())
    if K_ELECTRIC.match(company):
        reasons.append("K-Electric bills are not supported yet")
    if bill.tariff_code and not bill.tariff_code.upper().replace("-", "").startswith("A1"):
        reasons.append("Only residential (A-1) tariffs are supported")
    if bill.solar_net_metering:
        reasons.append("Solar net-metering bill")
    if bill.pro_rata:
        reasons.append("Pro-rata bill")
    if bill.arrears != 0:
        reasons.append("Bill includes arrears or credits")
    if bill.printed.income_tax:
        reasons.append("Bill includes income tax, which is not supported yet")
    gap = printed_gap(bill)
    if gap is not None and abs(gap) > TOLERANCE:
        reasons.append(f"The printed charges differ from the total by Rs {gap}. "
                       "A figure may be misread or missing: check every charge against the photo")
    if None not in (bill.previous_reading, bill.present_reading, bill.units):
        metered = (bill.present_reading - bill.previous_reading) * bill.multiplier
        if metered != bill.units:
            reasons.append(f"Meter readings give {metered} units but the bill shows {bill.units}")
    return reasons


def compare(bill: Bill, result: dict) -> list[dict]:
    rows = []
    for name, calculated in result["lines"].items():
        printed = getattr(bill.printed, name)
        rows.append({"charge": name, "printed": printed, "calculated": calculated,
                     "difference": None if printed is None else printed - calculated})
    return rows


def result_reasons(bill: Bill, result: dict) -> list[str]:
    reasons = []
    for row in compare(bill, result):
        if row["difference"] is not None and abs(row["difference"]) > TOLERANCE:
            reasons.append(f"{row['charge']} differs by Rs {row['difference']}")
    if bill.total_payable is not None:
        gap = bill.total_payable - bill.arrears - result["total"]
        if abs(gap) > TOLERANCE:
            reasons.append(f"Rs {gap} of the total is unverified")
    return reasons
