"""Turns the model's transcript of a bill (text, as printed) into typed values.

The model only copies text. Signs, dates, numbers and line types are decided here, where they can be tested.
"""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from pydantic import BaseModel, Field

# The logo replaces the last letter of some names, so "IESC" is IESCO.
PROVIDERS = (("LESCO", r"lesc|lahore"), ("IESCO", r"iesc|islamabad"), ("KE", r"\bke\b|kesc|k-?\s?electric|karachi"))
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
URDU_MONTHS = ("جنوری", "فروری", "مارچ", "اپریل", "مئی", "جون", "جولائی", "اگست", "ستمبر", "اکتوبر", "نومبر", "دسمبر")

# The first match wins, so the more specific names come first.
CHARGE_TYPES = (
    ("subsidy", r"subsid|relief"),
    ("fpa", r"\bfpa\b|\bfca\b|fuel"),
    ("quarterly_adjustment", r"quarter|\bqta\b"),
    ("surcharge", r"surcharge|\bphl\b"),
    ("meter_rent", r"\brent\b"),
    ("fixed", r"fixed"),
    ("energy", r"variable|cost of electricity|energy|electricity charges|peak"),
)
TAX_TYPES = (
    ("income_tax", r"income"),
    ("other_tax", r"extra|further|\btv\b|\brs tax"),
    ("gst", r"\bgst\b|sales tax"),
    ("electricity_duty", r"duty|\bed\b"),
    ("municipal_tax", r"muct|municipal|\bkmc\b"),
)


class Line(BaseModel):
    type: str
    label: str
    amount: Decimal


class MeterRow(BaseModel):
    label: Optional[str] = None
    mf: Optional[Decimal] = None
    previous: Optional[Decimal] = None
    current: Optional[Decimal] = None
    units: Optional[Decimal] = None


class Month(BaseModel):
    """One month of history. A blank payment is None, and a printed 0 is 0."""
    month: str
    units: Optional[Decimal] = None
    billed: Optional[Decimal] = None
    payment: Optional[Decimal] = None


class Bill(BaseModel):
    # Level 1 fields
    provider: Optional[str] = None
    tariff: Optional[str] = None
    sanctioned_load_kw: Optional[Decimal] = None
    bill_month: Optional[str] = None
    reading_date: Optional[date] = None
    issue_date: Optional[date] = None
    due_date: Optional[date] = None
    previous_reading: Optional[Decimal] = None
    current_reading: Optional[Decimal] = None
    units_consumed: Optional[Decimal] = None
    charges: list[Line] = Field(default_factory=list)
    total_charges: Optional[Decimal] = None
    taxes: list[Line] = Field(default_factory=list)
    total_taxes: Optional[Decimal] = None
    current_bill: Optional[Decimal] = None
    arrears: Optional[Decimal] = None
    payable_within_due_date: Optional[Decimal] = None
    payable_after_due_date: Optional[Decimal] = None
    # Used only for the bill check and the answers
    meter_rows: list[MeterRow] = Field(default_factory=list)
    late_until: Optional[date] = None
    late_until_text: Optional[str] = None
    late_surcharges: list[Decimal] = Field(default_factory=list)    # first stage, then the later stage
    late_payables: list[Decimal] = Field(default_factory=list)
    total_fpa: Optional[Decimal] = None     # a "Total FPA" line printed outside the charges section
    fpa_month: Optional[str] = None
    fpa_units: Optional[Decimal] = None
    fpa_rate: Optional[Decimal] = None
    net_metering_text: Optional[str] = None
    category: Optional[str] = None
    paid_stamp_amount: Optional[Decimal] = None
    history: list[Month] = Field(default_factory=list)      # months before the bill month, oldest first

    def level1(self) -> dict:
        """The JSON object for level1.csv."""
        def lines(items):
            return [{"type": line.type, "amount": plain(line.amount)} for line in items]
        return {
            "provider": self.provider, "tariff": self.tariff,
            "sanctioned_load_kw": plain(self.sanctioned_load_kw), "bill_month": self.bill_month,
            "reading_date": iso(self.reading_date), "issue_date": iso(self.issue_date),
            "due_date": iso(self.due_date), "previous_reading": plain(self.previous_reading),
            "current_reading": plain(self.current_reading), "units_consumed": plain(self.units_consumed),
            "charges": lines(self.charges), "total_charges": plain(self.total_charges),
            "taxes": lines(self.taxes), "total_taxes": plain(self.total_taxes),
            "current_bill": plain(self.current_bill), "arrears": plain(self.arrears),
            "payable_within_due_date": plain(self.payable_within_due_date),
            "payable_after_due_date": plain(self.payable_after_due_date),
        }


def plain(value: Optional[Decimal]):
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


def iso(value: Optional[date]) -> Optional[str]:
    return value.isoformat() if value else None


def number(text) -> Optional[Decimal]:
    """'Rs. 19,964' -> 19964, '38209CR' -> -38209, '39411 / 2' (amount / age) -> 39411. Words -> None."""
    if text is None:
        return None
    text = str(text).split("/")[0].replace(",", "").replace("\u2212", "-").strip()
    text = re.sub(r"(?i)^(rs|pkr)\.?\s*", "", text)
    match = re.fullmatch(r"(?i)(-?)\s*(\d+(?:\.\d+)?|\.\d+)\s*(cr|-|kw|%|units)?", text)
    if not match:
        return None
    try:
        value = Decimal(match[2])
    except InvalidOperation:
        return None
    credit = (match[3] or "").lower() in ("cr", "-")
    return -value if match[1] or credit else value


def month_of(text) -> Optional[str]:
    """'Sep25', 'JUL 2026', 'APR-26', '08/26' or '2026-04' -> '2026-04'."""
    text = str(text or "").strip().lower()
    if match := re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", text):
        return text
    if match := re.fullmatch(r"(0?[1-9]|1[0-2])/(?:20)?(\d\d)", text):
        return f"20{match[2]}-{int(match[1]):02d}"
    match = re.fullmatch(r"([a-z]{3})[a-z]*[\s.\-']*(?:20)?(\d\d)", text)
    if match and match[1] in MONTHS:
        return f"20{match[2]}-{MONTHS.index(match[1]) + 1:02d}"
    return None


def date_of(text) -> Optional[date]:
    """'22nd Sep 2026', '24 AUG 26', '08-Sep-2026' or '04/05/26' (day first) -> a date."""
    text = re.sub(r"(?i)\b(\d{1,2})(st|nd|rd|th)\b", r"\1", str(text or "").strip())
    text = re.sub(r"[\s\-/.]+", " ", text).title()
    for pattern in ("%d %b %y", "%d %b %Y", "%d %B %Y", "%d %B %y", "%d %m %y", "%d %m %Y", "%Y %m %d"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def last_date(text, near: Optional[date]) -> Optional[date]:
    """The last date in a phrase such as 'Till 12-OCT-26' or '22-Apr - 24-Apr'. A missing year is taken from `near`."""
    found = re.findall(r"(?i)\d{1,2}[\s/-]*(?:[a-z]{3,9}|\d{1,2})(?:[\s/-]+(?:20)?\d\d(?![\s-]*[a-z]))?", str(text or ""))
    if not found:
        return None
    value = date_of(found[-1])
    if value is None and near and (value := date_of(f"{found[-1]} {near.year}")) and value < near:
        value = value.replace(year=near.year + 1)
    return value


def shift(month: str, by: int) -> str:
    index = int(month[:4]) * 12 + int(month[5:]) - 1 + by
    return f"{index // 12}-{index % 12 + 1:02d}"


def fpa_month_of(data: dict, bill_month: Optional[str], charges: list[Line], history: list[Month]) -> Optional[str]:
    """The month the fuel adjustment is for, from an English line, the Urdu sentence or the units it was charged on."""
    labels = [line.label for line in charges if line.type == "fpa"] + [data.get("fpa_month")]
    for label in labels:
        match = re.search(r"(?i)[a-z]{3,9}[\s-]*(?:20)?\d\d$", str(label or "").strip())
        month = month_of(match[0]) if match else None
        if month and (not bill_month or month < bill_month):
            return month
    if not bill_month:
        return None
    # Arabic forms of two letters are sometimes returned for the Urdu ones.
    sentence = f"{data.get('fpa_sentence') or ''} {data.get('fpa_month') or ''}"
    sentence = sentence.replace("\u064a", "\u06cc").replace("\u0643", "\u06a9")
    sentence = re.sub("جوا?ل?ا?[ئی]+", "جولائی", sentence)    # the model often drops a letter of July
    named = next((shift(bill_month, -i) for i in range(1, 13)
                  if URDU_MONTHS[int(shift(bill_month, -i)[5:]) - 1] in sentence), None)
    # The sentence also prints the units of that month. If they fit another recent month, the name was misread.
    by_month = {row.month: row.units for row in history}
    total = number(data.get("total_fpa"))
    seen = {number(data.get("fpa_units")), *map(number, re.findall(r"\d+", str(data.get("fpa_sentence") or "")))}
    seen -= {None, Decimal(0), Decimal(bill_month[2:4]), total}
    if by_month.get(named) not in seen:
        same = [m for m in (shift(bill_month, -i) for i in range(1, 5)) if by_month.get(m) in seen]
        if len(same) == 1:
            return same[0]
    return named


def fuel_details(units, rate, amount, used) -> tuple[Optional[Decimal], Optional[Decimal]]:
    """Units and rate of the fuel adjustment, kept only if other printed figures support them.

    They are small print that the model often misreads. `used` is the history table's units for the adjustment month.
    """
    for candidate in (units, used):
        if candidate and rate and amount and abs(candidate * rate - amount) <= 1:
            return candidate, rate
    if units and used is not None and abs(units - used) <= 1:
        # Total FPA includes tax, so it can be somewhat more than units x rate.
        fits = rate and amount and 1 <= amount / (units * rate) <= Decimal("1.35")
        return units, rate if fits else None
    return None, None


def line_type(label: str, types, default: str) -> str:
    return next((name for name, pattern in types if re.search(pattern, label.lower())), default)


def _lines(rows, types, default) -> list[Line]:
    """Blank lines and lines printed as 0 are left out."""
    found = []
    for row in rows or []:
        amount, label = number(row.get("amount")), str(row.get("label") or "")
        if not amount or re.match(r"(?i)\s*(sub\s*)?total(?! electricity)|\s*net electricity", label):
            continue
        kind = line_type(label, types, default)
        # Some bills print the subsidy without a minus sign under a heading that means it is taken off.
        found.append(Line(type=kind, label=label, amount=-abs(amount) if kind == "subsidy" else amount))
    return found


def _history(data: dict, bill_month: Optional[str]) -> list[Month]:
    months: dict[str, Month] = {}
    rows = [row for row in data.get("history") or [] if isinstance(row, dict)]
    names = [str(row.get("month") or "")[:3].lower() for row in rows]
    # A chart labels its bars with month names only, so count back from the bill month.
    from_position = (bill_month and len(rows) == 13 and names[-1] == MONTHS[int(bill_month[5:]) - 1]
                     and names == [MONTHS[int(shift(bill_month, i - 12)[5:]) - 1] for i in range(13)])
    for index, row in enumerate(rows):
        month = shift(bill_month, index - 12) if from_position else month_of(row.get("month"))
        if month and month not in months:
            months[month] = Month(month=month, units=number(row.get("units")), billed=number(row.get("bill")),
                                  payment=number(row.get("payment")))
    for row in data.get("payment_history") or []:
        month = month_of(row.get("month")) if isinstance(row, dict) else None
        if month:
            entry = months.setdefault(month, Month(month=month))
            entry.billed, entry.payment = number(row.get("bill")), number(row.get("payment"))
    if bill_month:
        months = {m: row for m, row in months.items() if shift(bill_month, -12) <= m < bill_month}
    return [months[m] for m in sorted(months)]


def build(data: dict) -> Bill:
    """Transcript -> Bill."""
    rows = [MeterRow(label=row.get("label"), mf=number(row.get("mf")), previous=number(row.get("previous")),
                     current=number(row.get("current")), units=number(row.get("units")))
            for row in data.get("meter_rows") or [] if isinstance(row, dict)]
    # With several meter rows (peak and off-peak, or import and export) no single reading is printed.
    single = rows[0] if len(rows) == 1 else MeterRow()
    units = number(data.get("units_consumed")) if len(rows) != 1 or single.units is None else single.units
    bill_month = month_of(data.get("bill_month"))
    late = [row for row in data.get("late_payment") or [] if isinstance(row, dict)]
    due, within = date_of(data.get("due_date")), number(data.get("payable_within_due_date"))
    payables = [v for v in (number(row.get("payable")) for row in late) if v is not None]
    if within is not None and within < 0:
        payables = []   # an account in credit prints words such as "NOT TO BE PAID" here
    until = next((row.get("until") for row in late if row.get("until")), None)
    charges = _lines(data.get("charge_lines"), CHARGE_TYPES, "other")
    history = _history(data, bill_month)
    fpa_month = fpa_month_of(data, bill_month, charges, history)
    name = str(data.get("provider") or "").lower()
    total_fpa = number(data.get("total_fpa"))
    fuel = [line.amount for line in charges if line.type == "fpa"]
    fpa_units, fpa_rate = fuel_details(number(data.get("fpa_units")), number(data.get("fpa_rate")),
                                       sum(fuel) if fuel else total_fpa,
                                       next((row.units for row in history if row.month == fpa_month), None))
    # One line named only "Taxes" is a combined amount, not a breakdown.
    tax_rows = [row for row in data.get("tax_lines") or []
                if not re.fullmatch(r"(?i)\s*(total\s*)?taxes[\s\d.%]*", str(row.get("label") or ""))]
    provider = next((key for key, pattern in PROVIDERS if re.search(pattern, name)), None)
    text = lambda key: str(data[key]).strip() or None if data.get(key) else None
    return Bill(
        provider=provider, tariff=text("tariff"),
        sanctioned_load_kw=number(data.get("sanctioned_load")), bill_month=bill_month,
        reading_date=date_of(data.get("reading_date")), issue_date=date_of(data.get("issue_date")),
        due_date=due, previous_reading=single.previous, current_reading=single.current,
        units_consumed=units, charges=charges, total_charges=number(data.get("total_charges")),
        taxes=_lines(tax_rows, TAX_TYPES, "other_tax"), total_taxes=number(data.get("total_taxes")),
        current_bill=number(data.get("current_bill")), arrears=number(data.get("arrears")),
        payable_within_due_date=within,
        payable_after_due_date=max(payables) if payables else None,
        meter_rows=rows, late_until=last_date(until, due), late_until_text=until, late_payables=payables,
        late_surcharges=[v for v in (number(row.get("surcharge")) for row in late) if v is not None],
        total_fpa=total_fpa, fpa_month=fpa_month, fpa_units=fpa_units,
        fpa_rate=fpa_rate, net_metering_text=text("net_metering_text"),
        category=text("category"), paid_stamp_amount=number(data.get("paid_stamp_amount")),
        history=history,
    )
