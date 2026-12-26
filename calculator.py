"""Deterministic bill calculation. All money is Decimal; no LLM is involved."""
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import yaml

from schema import Bill

PAISA = Decimal("0.01")
# Bills may print the short or the full company name.
CITIES = {"LESCO": "LAHORE", "FESCO": "FAISALABAD", "GEPCO": "GUJRANWALA", "MEPCO": "MULTAN"}


class TariffNotConfigured(Exception):
    """A rate needed for this bill is missing from the tariff file."""


def load_tariff(path):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _covers(tariff, month):
    start = str(tariff.get("effective_from") or "")[:7]
    end = str(tariff.get("effective_to") or "9999-12")[:7]
    return bool(start) and start <= month <= end


def tariff_for(month, folder):
    """Load the one tariff file in folder whose effective dates cover month (YYYY-MM)."""
    found = {}
    for path in sorted(Path(folder).glob("*.yaml")):
        tariff = load_tariff(path) or {}
        if _covers(tariff, month):
            found[path.name] = tariff
    if not found:
        raise TariffNotConfigured(f"No tariff file covers {month}")
    if len(found) > 1:
        raise TariffNotConfigured(f"More than one tariff file covers {month}: " + ", ".join(found))
    return next(iter(found.values()))


def _number(value, name):
    if value is None:
        raise TariffNotConfigured(f"Missing tariff value: {name}")
    return Decimal(str(value))


def _for_company(value, company):
    """Pick this company's rate when a tax differs by province."""
    if not isinstance(value, dict):
        return value
    name = (company or "").upper()
    return next((rate for code, rate in value.items() if code in name or CITIES[code] in name), None)


def _money(value):
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def _slab_index(slabs, units, category):
    for i, slab in enumerate(slabs):
        if slab["up_to"] is None or units <= slab["up_to"]:
            return i
    hint = " Check the protected answer." if category == "protected" else ""
    raise TariffNotConfigured(f"No {category} rate covers {units} units.{hint}")


def _energy(slabs, units, category):
    index = _slab_index(slabs, units, category)
    if category == "protected":
        # Protected homes keep the cheaper rate for the earlier block.
        energy, lower = Decimal("0"), 0
        for i, s in enumerate(slabs[: index + 1]):
            upper = units if i == index else s["up_to"]
            energy += (upper - lower) * _number(s["rate"], f"{category} rate {i + 1}")
            lower = upper
        return energy, f"Protected: {units} units priced block by block"
    # Unprotected homes pay the reached slab's rate on every unit.
    rate = _number(slabs[index]["rate"], f"{category} rate {index + 1}")
    return units * rate, f"Unprotected: all {units} units priced at Rs {rate} per unit"


def judge_protected(bill: Bill, tariff: dict):
    """Work out how the bill was charged. Return (True, False or None if unclear, reason)."""
    if bill.units is None:
        return None, "The units are missing."
    limit = tariff["slabs"]["protected"][-1]["up_to"]
    if bill.units > limit:
        return False, f"{bill.units} units is above the {limit}-unit limit for protected rates."
    if bill.printed.energy is None:
        return None, "The energy charge is missing."
    matches = []
    for category in ("protected", "unprotected"):
        try:
            energy, _ = _energy(tariff["slabs"][category], bill.units, category)
        except TariffNotConfigured:
            continue
        if abs(energy - bill.printed.energy) <= 1:
            matches.append(category)
    if len(matches) != 1:
        return None, "The energy charge does not clearly match protected or unprotected rates."
    return matches[0] == "protected", f"The energy charge matches the {matches[0]} rate."


def fill_protected(bill: Bill, folder):
    """Fill a blank protected answer when the bill itself settles it. Return (bill, reason)."""
    if bill.protected is not None or bill.billing_month is None:
        return bill, None
    try:
        answer, reason = judge_protected(bill, tariff_for(bill.billing_month, folder))
    except TariffNotConfigured as error:
        return bill, str(error)
    if answer is None:
        return bill, f"Could not tell if this customer is protected. {reason}"
    return bill.model_copy(update={"protected": answer}), reason


def _effect(name, amount):
    if amount == 0:
        return f"The {name} is zero."
    return f"The {name} {'lowered' if amount < 0 else 'raised'} this bill by Rs {abs(amount)}."


def adjustment_note(fca, qta) -> str:
    return " ".join([_effect("fuel adjustment", fca), _effect("quarterly adjustment", qta),
                     _effect("total of these two adjustments", fca + qta)])


def _change(name, before, now):
    if now == before:
        return f"{name}: {now}, the same as last month."
    word = "more" if now > before else "less"
    return f"{name}: {before} last month, {now} this month, {abs(now - before)} {word}."


def month_before(month: str) -> str:
    year, number = int(month[:4]), int(month[5:7])
    return f"{year - 1}-12" if number == 1 else f"{year}-{number - 1:02d}"


def month_after(month: str) -> str:
    year, number = int(month[:4]), int(month[5:7])
    return f"{year + 1}-01" if number == 12 else f"{year}-{number + 1:02d}"


def check_history(bill: Bill):
    """Leave out months whose bill is far too big for their units, usually a lost digit. Return (bill, months)."""
    def doubtful(units, amount):
        return None not in (units, amount) and amount >= 3000 and amount > 200 * units

    months = [row.month for row in bill.history if doubtful(row.units, row.bill)]
    update = {"history": [row for row in bill.history if row.month not in months]}
    # Last month's figures follow the table, so correcting a row is enough.
    last = next((row for row in bill.history if bill.billing_month and row.month == month_before(bill.billing_month)),
                None)
    units, amount = (last.units, last.bill) if last else (bill.previous_units, bill.previous_total)
    if doubtful(units, amount):
        units = amount = None
    return bill.model_copy(update={**update, "previous_units": units, "previous_total": amount}), months


def change_note(bill: Bill, tariff: dict | None = None) -> str:
    """Compare with last month, so the model never has to subtract. Without a tariff, leave out the rates."""
    notes = []
    if None not in (bill.previous_units, bill.units):
        notes.append(_change("Units", bill.previous_units, bill.units))
        slabs = tariff["slabs"]["unprotected"] if tariff else []
        index = _slab_index(slabs, bill.units, "unprotected") if tariff else 0
        if not bill.protected and index and bill.previous_units <= slabs[index - 1]["up_to"]:
            notes.append(f"This month is above {slabs[index - 1]['up_to']} units, so every unit is charged "
                         f"at Rs {slabs[index]['rate']}.")
    if None not in (bill.previous_total, bill.total_payable):
        notes.append(_change("Bill in Rs", bill.previous_total, bill.total_payable))
    return " ".join(notes)


MONTHS = ("January February March April May June July August September October November "
          "December").split()


def month_name(month: str) -> str:
    return f"{MONTHS[int(month[5:7]) - 1]} {month[:4]}"


def history_note(bill: Bill) -> str:
    """Compare usage across the months printed on the bill."""
    rows = [row for row in bill.history if row.month < bill.billing_month]
    if not rows or bill.units is None:
        return ""

    def named(units):
        return " and ".join(month_name(row.month) for row in rows if row.units == units) + f" with {units} units"

    past = [row.units for row in rows]
    average = (Decimal(sum(past)) / len(past)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    this = month_name(bill.billing_month)
    top = f"this month, {this}, with {bill.units} units" if bill.units > max(past) else named(max(past))
    notes = ["Units by month: " + ", ".join(f"{month_name(row.month)} {row.units}" for row in rows)
             + f", {this} {bill.units} (this month).",
             f"Highest usage: {top}."]
    if bill.units > max(past):
        notes.append(f"Highest before this month: {named(max(past))}.")
    notes.append(f"Lowest before this month: {named(min(past))}.")
    word = "above" if bill.units >= average else "below"
    notes.append(f"Average of the {len(past)} earlier months: {average} units. This month is "
                 f"{abs(bill.units - average)} {word} that average.")
    year_ago = f"{int(bill.billing_month[:4]) - 1}{bill.billing_month[4:]}"
    for row in rows:
        if row.month == year_ago:
            word = "more" if bill.units >= row.units else "fewer"
            notes.append(f"Same month last year, {month_name(year_ago)}: {row.units} units. This month is "
                         f"{abs(bill.units - row.units)} {word} than that month.")
    units = {row.month: row.units for row in rows}
    last = month_before(bill.billing_month)
    if last not in units:
        notes.append(f"The units for last month, {month_name(last)}, could not be read clearly.")
    earlier = month_before(last)
    if earlier in units:
        word = "more" if bill.units >= units[earlier] else "fewer"
        notes.append(f"Two months ago, {month_name(earlier)}: {units[earlier]} units. This month is "
                     f"{abs(bill.units - units[earlier])} {word} than that month.")
    # Nobody can know later usage, but the same months last year are a fair guide.
    first = month_after(year_ago)
    coming = [m for m in (first, month_after(first)) if m in units]
    if coming:
        notes.append("The coming months, one year ago: "
                     + ", ".join(f"{month_name(m)} {units[m]} units" for m in coming) + ".")
    return " ".join(notes)


def saving_note(bill: Bill, tariff: dict) -> str:
    """Show what lower usage costs at this month's rates, for homes that are not protected."""
    slabs = tariff["slabs"]["unprotected"]
    if bill.protected or bill.units is None:
        return ""
    lower = [s for s in slabs[:_slab_index(slabs, bill.units, "unprotected")] if s["rate"] is not None]
    if not lower:
        return ""
    rates = "; ".join(f"up to {s['up_to']} units, Rs {s['rate']} per unit" for s in lower)
    return (f"Lower rates, charged on all units: {rates}. These are this month's rates and later "
            "months may differ.")


def calculate(bill: Bill, tariff: dict) -> dict:
    """Return {"lines": {name: Decimal}, "total": Decimal, "slab_note": str, "fixed_note": str, "fca_note": str,
    "change_note": str, "saving_note": str, "history_note": str, "adjustment_note": str}."""
    month = (tariff.get("adjustments") or {}).get(bill.billing_month) or {}
    # A forward-looking fuel charge applies to this month's units, so no earlier month is needed.
    forward = "ffca_rate" in month
    needed = ("billing_month", "protected", "units", "sanctioned_load_kw") + (() if forward else ("fca_units",))
    missing = [f for f in needed if getattr(bill, f) is None]
    if missing:
        raise ValueError("Missing bill fields: " + ", ".join(missing))

    if not _covers(tariff, bill.billing_month):
        raise TariffNotConfigured(f"Tariff file does not cover {bill.billing_month}")

    category = "protected" if bill.protected else "unprotected"
    slabs = tariff["slabs"][category]
    index = _slab_index(slabs, bill.units, category)
    slab = slabs[index]

    energy, note = _energy(slabs, bill.units, category)

    fixed = _number(slab["fixed"], f"{category} fixed charge {index + 1}")
    per_kw = tariff["fixed_charge_basis"] == "per_kw"
    fixed_note = f"Fixed charge: Rs {fixed} " + (
        f"for each kW of sanctioned load, which is {bill.sanctioned_load_kw} kW." if per_kw else "for the connection.")
    # The nearest lower amount, so a reply never says usage makes no difference.
    lower = next((s for s in reversed(slabs[:index]) if s["fixed"] is not None and s["fixed"] < slab["fixed"]), None)
    if lower:
        fixed_note += f" Up to {lower['up_to']} units it is Rs {lower['fixed']}{' per kW' if per_kw else ''}."
    if per_kw:
        fixed *= bill.sanctioned_load_kw
    elif tariff["fixed_charge_basis"] != "per_connection":
        raise TariffNotConfigured("fixed_charge_basis must be per_kw or per_connection")

    if not month:
        raise TariffNotConfigured(f"No adjustments entered for {bill.billing_month}")

    surcharge = tariff.get("fc_surcharge_rate")
    if isinstance(surcharge, dict):
        surcharge = surcharge.get(category)

    rate_name, fca_units = ("ffca_rate", bill.units) if forward else ("fca_rate", bill.fca_units)
    fca_rate = _number(month.get(rate_name), rate_name)
    fca = fca_units * fca_rate
    fca_note = f"Fuel adjustment: {fca_units} units at Rs {fca_rate}"
    if forward:
        fca_note += ", on this month's units"
    # Some months also return fuel savings held back earlier, on this month's units.
    if "retained_fca_rate" in month and not bill.protected:
        retained = _number(month["retained_fca_rate"], "retained_fca_rate")
        fca += bill.units * retained
        fca_note += f", plus retained adjustment: {bill.units} units at Rs {retained}"

    lines = {
        "energy": _money(energy),
        "fixed": _money(fixed),
        "surcharge": _money(bill.units * _number(surcharge, "fc_surcharge_rate")),
        "fca": _money(fca),
        "qta": _money(bill.units * _number(month.get("qta_rate"), "qta_rate")),
    }
    # Order matters: GST may include duty in its base.
    percent = {}
    for tax in ("duty", "gst"):
        rule = tariff[tax]
        exempt = tax == "duty" and bill.duty_exempt
        percent[tax] = Decimal("0") if exempt else _number(
            _for_company(rule["percent"], bill.company), f"{tax} percent") / 100
        base = sum((lines[name] for name in rule["base"]), Decimal("0"))
        lines[tax] = _money(base * percent[tax])
    # Bills print the taxes on the fuel adjustment separately from duty and GST.
    fca_duty = lines["fca"] * percent["duty"]
    lines["fca_taxes"] = _money(fca_duty + (lines["fca"] + fca_duty) * percent["gst"])
    # Not every connection is charged the TV fee, so a printed 0 is accepted.
    no_tv_fee = bill.printed.tv_fee == 0
    lines["tv_fee"] = _money(Decimal("0") if no_tv_fee else _number(tariff.get("tv_fee"), "tv_fee"))

    # Active taxpayers are exempt and the app cannot check that, so follow whether the bill charges it.
    if bill.printed.income_tax:
        rule = tariff.get("income_tax") or {}
        amount = sum(lines.values(), Decimal("0"))
        rate = _number(rule.get("percent"), "income_tax percent") / 100
        due = amount >= _number(rule.get("from_amount"), "income_tax from_amount")
        lines["income_tax"] = _money(amount * rate) if due else Decimal("0.00")

    return {"lines": lines, "total": sum(lines.values(), Decimal("0")), "slab_note": note,
            "fixed_note": fixed_note,
            "fca_note": fca_note, "change_note": change_note(bill, tariff),
            "saving_note": saving_note(bill, tariff),
            "history_note": history_note(bill),
            "adjustment_note": adjustment_note(lines["fca"], lines["qta"])}
