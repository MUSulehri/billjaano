"""Deterministic bill calculation. All money is Decimal; no LLM is involved."""
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import yaml

from schema import Bill

PAISA = Decimal("0.01")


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
    return bill.model_copy(update={"protected": answer}), reason


def _effect(name, amount):
    if amount == 0:
        return f"The {name} is zero."
    return f"The {name} {'lowered' if amount < 0 else 'raised'} this bill by Rs {abs(amount)}."


def _change(name, before, now):
    if now == before:
        return f"{name}: {now}, the same as last month."
    word = "more" if now > before else "less"
    return f"{name}: {before} last month, {now} this month, {abs(now - before)} {word}."


def change_note(bill: Bill, tariff: dict) -> str:
    """Compare with last month, so the model never has to subtract."""
    notes = []
    if None not in (bill.previous_units, bill.units):
        notes.append(_change("Units", bill.previous_units, bill.units))
        limit = tariff["slabs"]["protected"][-1]["up_to"]
        if bill.previous_units <= limit < bill.units:
            notes.append(f"This month is above {limit} units, so protected rates cannot apply to it.")
    if None not in (bill.previous_total, bill.total_payable):
        notes.append(_change("Bill in Rs", bill.previous_total, bill.total_payable))
    return " ".join(notes)


def calculate(bill: Bill, tariff: dict) -> dict:
    """Return {"lines": {name: Decimal}, "total": Decimal, "slab_note": str, "fca_note": str,
    "change_note": str, "adjustment_note": str}."""
    needed = ("billing_month", "protected", "units", "sanctioned_load_kw", "fca_units")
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
    if tariff["fixed_charge_basis"] == "per_kw":
        fixed *= bill.sanctioned_load_kw
    elif tariff["fixed_charge_basis"] != "per_connection":
        raise TariffNotConfigured("fixed_charge_basis must be per_kw or per_connection")

    month = (tariff.get("adjustments") or {}).get(bill.billing_month)
    if not month:
        raise TariffNotConfigured(f"No adjustments entered for {bill.billing_month}")

    surcharge = tariff.get("fc_surcharge_rate")
    if isinstance(surcharge, dict):
        surcharge = surcharge.get(category)

    fca_rate = _number(month.get("fca_rate"), "fca_rate")
    fca = bill.fca_units * fca_rate
    fca_note = f"Fuel adjustment: {bill.fca_units} units at Rs {fca_rate}"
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
        percent[tax] = Decimal("0") if exempt else _number(rule["percent"], f"{tax} percent") / 100
        base = sum((lines[name] for name in rule["base"]), Decimal("0"))
        lines[tax] = _money(base * percent[tax])
    # Bills print the taxes on the fuel adjustment separately from duty and GST.
    fca_duty = lines["fca"] * percent["duty"]
    lines["fca_taxes"] = _money(fca_duty + (lines["fca"] + fca_duty) * percent["gst"])
    # Not every connection is charged the TV fee, so a printed 0 is accepted.
    no_tv_fee = bill.printed.tv_fee == 0
    lines["tv_fee"] = _money(Decimal("0") if no_tv_fee else _number(tariff.get("tv_fee"), "tv_fee"))

    return {"lines": lines, "total": sum(lines.values(), Decimal("0")), "slab_note": note,
            "fca_note": fca_note, "change_note": change_note(bill, tariff),
            "adjustment_note": _effect("fuel adjustment", lines["fca"]) + " "
                               + _effect("quarterly adjustment", lines["qta"]) + " "
                               + _effect("total of these two adjustments", lines["fca"] + lines["qta"])}
