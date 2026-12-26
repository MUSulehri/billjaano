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
    raise TariffNotConfigured(f"No {category} slab covers {units} units")


def calculate(bill: Bill, tariff: dict) -> dict:
    """Return {"lines": {name: Decimal}, "total": Decimal, "slab_note": str}."""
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

    if bill.protected:
        # Protected homes keep the cheaper rate for the earlier block.
        energy, lower = Decimal("0"), 0
        for i, s in enumerate(slabs[: index + 1]):
            upper = bill.units if i == index else s["up_to"]
            energy += (upper - lower) * _number(s["rate"], f"{category} rate {i + 1}")
            lower = upper
        note = f"Protected: {bill.units} units priced block by block"
    else:
        # Unprotected homes pay the reached slab's rate on every unit.
        rate = _number(slab["rate"], f"{category} rate {index + 1}")
        energy = bill.units * rate
        note = f"Unprotected: all {bill.units} units priced at Rs {rate} per unit"

    fixed = _number(slab["fixed"], f"{category} fixed charge {index + 1}")
    if tariff["fixed_charge_basis"] == "per_kw":
        fixed *= bill.sanctioned_load_kw
    elif tariff["fixed_charge_basis"] != "per_connection":
        raise TariffNotConfigured("fixed_charge_basis must be per_kw or per_connection")

    month = (tariff.get("adjustments") or {}).get(bill.billing_month)
    if not month:
        raise TariffNotConfigured(f"No adjustments entered for {bill.billing_month}")

    lines = {
        "energy": _money(energy),
        "fixed": _money(fixed),
        "surcharge": _money(bill.units * _number(tariff.get("fc_surcharge_rate"), "fc_surcharge_rate")),
        "fca": _money(bill.fca_units * _number(month.get("fca_rate"), "fca_rate")),
        "qta": _money(bill.units * _number(month.get("qta_rate"), "qta_rate")),
    }
    # Order matters: GST may include duty in its base.
    percent = {}
    for tax in ("duty", "gst"):
        rule = tariff[tax]
        percent[tax] = _number(rule["percent"], f"{tax} percent") / 100
        base = sum((lines[name] for name in rule["base"]), Decimal("0"))
        lines[tax] = _money(base * percent[tax])
    # Bills print the taxes on the fuel adjustment separately from duty and GST.
    fca_duty = lines["fca"] * percent["duty"]
    lines["fca_taxes"] = _money(fca_duty + (lines["fca"] + fca_duty) * percent["gst"])
    lines["tv_fee"] = _money(_number(tariff.get("tv_fee"), "tv_fee"))

    return {"lines": lines, "total": sum(lines.values(), Decimal("0")), "slab_note": note}
