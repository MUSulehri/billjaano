"""The four bill checks and the case status. They compare printed values and never change them."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from bill import Bill

MATCH, MISMATCH, UNKNOWN = "Match", "Doesn't match", "Can't check"
READY, REVIEW = "Ready", "Needs review"
TOLERANCE = Decimal(1)
REASONS = {"Units": "The meter readings don't match the units consumed.",
           "Charges": "The charge lines don't add up to the total charges.",
           "Taxes": "The tax lines don't add up to the total taxes.",
           "Current bill": "Charges and taxes don't add up to the current bill."}


@dataclass
class Check:
    name: str
    result: str
    detail: str
    gap: Optional[Decimal] = None    # set only when the figures do not match


def show(value: Decimal) -> str:
    return f"{value:,}"


def _compare(name: str, working: str, found: Decimal, label: str, printed: Decimal) -> Check:
    gap = abs(found - printed)
    detail = f"{working} = {show(found)}, against {label} of {show(printed)}"
    if gap <= TOLERANCE:
        return Check(name, MATCH, detail + ".")
    return Check(name, MISMATCH, f"{detail}. The difference is {show(gap)}. Please review it: a value may have been "
                                 "misread, or a line may be printed elsewhere on the bill.", gap)


def _units(bill: Bill) -> Check:
    if len(bill.meter_rows) > 1:
        return Check("Units", UNKNOWN, f"The bill prints {len(bill.meter_rows)} meter rows, not one pair of readings.")
    if None in (bill.previous_reading, bill.current_reading, bill.units_consumed):
        return Check("Units", UNKNOWN, "A reading or the units consumed could not be read.")
    factor = (bill.meter_rows[0].mf if bill.meter_rows else None) or Decimal(1)
    working = f"{show(bill.current_reading)} - {show(bill.previous_reading)}"
    if factor != 1:
        working = f"({working}) x MF {factor}"
    return _compare("Units", working, (bill.current_reading - bill.previous_reading) * factor, "units consumed",
                    bill.units_consumed)


def _sum(name: str, lines, total: Optional[Decimal], label: str) -> Check:
    if not lines:
        return Check(name, UNKNOWN, f"No separate {name.lower()} lines are printed on the bill, or none could be read.")
    if total is None:
        return Check(name, UNKNOWN, f"No {label} is printed, or it could not be read.")
    return _compare(name, f"Sum of {len(lines)} lines", sum(line.amount for line in lines), label, total)


def _current_bill(bill: Bill) -> Check:
    if None in (bill.total_charges, bill.total_taxes, bill.current_bill):
        return Check("Current bill", UNKNOWN, "Total charges, total taxes or the current bill could not be read.")
    check = _compare("Current bill", f"{show(bill.total_charges)} + {show(bill.total_taxes)}",
                     bill.total_charges + bill.total_taxes, "a current bill", bill.current_bill)
    if check.result == MISMATCH and bill.total_fpa is not None:
        gap = bill.total_charges + bill.total_taxes - bill.current_bill
        if abs(gap - bill.total_fpa) <= TOLERANCE:
            check.detail += f" The bill prints a separate Total FPA of {show(bill.total_fpa)}, which equals the gap."
    return check


def run_checks(bill: Bill) -> list[Check]:
    return [_units(bill), _sum("Charges", bill.charges, bill.total_charges, "total charges"),
            _sum("Taxes", bill.taxes, bill.total_taxes, "total taxes"), _current_bill(bill)]


def review_reasons(bill: Bill) -> list[str]:
    """Why a person should look at this bill, in plain words. Empty when it is ready."""
    reasons = [f"The {label} could not be read." for label, value in (
        ("due date", bill.due_date), ("amount payable by the due date", bill.payable_within_due_date)) if value is None]
    for check in run_checks(bill):
        if check.result == MISMATCH:
            unit = f"{show(check.gap)} units" if check.name == "Units" else f"PKR {show(check.gap)}"
            fpa = " This equals the Total FPA printed separately." if "equals the gap" in check.detail else ""
            reasons.append(f"{REASONS[check.name]} Difference: {unit}.{fpa}")
    return reasons


def status(bill: Bill) -> str:
    return REVIEW if review_reasons(bill) else READY


def reading_problems(bill: Bill) -> list[str]:
    """Signs that the photo was misread. Used to decide on a second reading, never to change a value."""
    problems = [f"{c.name}: {c.detail}" for c in run_checks(bill)
                if c.result == MISMATCH and "equals the gap" not in c.detail]
    for field in ("provider", "tariff", "sanctioned_load_kw", "bill_month", "reading_date", "issue_date", "due_date",
                  "total_charges", "total_taxes", "current_bill", "payable_within_due_date"):
        if getattr(bill, field) is None:
            problems.append(f"{field} is missing")
    within = bill.payable_within_due_date
    if within is not None and len(bill.late_payables) == len(bill.late_surcharges) == 2:
        for surcharge, payable in zip(bill.late_surcharges, bill.late_payables):
            if abs(within + surcharge - payable) > 2:
                problems.append(f"late payment: {within} + {surcharge} is not {payable}")
    if bill.current_bill is not None and within is not None and within > 0:
        whole = bill.current_bill + (bill.total_fpa or 0) + (bill.arrears or 0)
        if abs(whole - within) > 2:
            problems.append(f"current bill, total FPA and arrears add up to {whole}, not {within}")
    if len(bill.history) != 12 or any(row.units is None for row in bill.history):
        problems.append(f"history has {sum(r.units is not None for r in bill.history)} of 12 earlier months with units")
    if bill.late_until and bill.due_date and bill.late_until <= bill.due_date:
        problems.append("the late payment cut-off date is not after the due date")
    fuel = bill.total_fpa or any(line.type == "fpa" for line in bill.charges)
    if fuel and not bill.fpa_month:
        problems.append("the month of the fuel adjustment (FPA) is missing")
    return problems
