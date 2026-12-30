"""Answers worked out in code from one bill. No figure here comes from a model or from outside the bill.

Each function answers one kind of question and returns plain English that shows the figures used.
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable, Optional

from bill import MONTHS, Bill, Month, shift

NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
         "November", "December")
SUMMER, WINTER = (6, 7, 8), (12, 1, 2)
NO_HISTORY = "The bill does not show enough monthly history that can be read, so I can't work this out from the bill."


# ---------- formatting ----------

def money(value: Decimal) -> str:
    value = value.quantize(Decimal("0.01"), ROUND_HALF_UP)
    return f"PKR {value:,.0f}" if value == value.to_integral_value() else f"PKR {value:,.2f}"


def about(value: Decimal) -> str:
    return f"PKR {value.quantize(Decimal(1), ROUND_HALF_UP):,}"


def num(value: Decimal, places: int = 1) -> str:
    value = value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
    return f"{value:,.0f}" if value == value.to_integral_value() else f"{value:,}"


def name(month: str) -> str:
    return f"{NAMES[int(month[5:]) - 1]} {month[:4]}"


def day(value) -> str:
    return f"{value.day} {NAMES[value.month - 1]} {value.year}"


def percent(part: Decimal, whole: Decimal) -> str:
    return f"{num(abs(part) * 100 / abs(whole))}%"


def listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# ---------- shared figures ----------

def usage(bill: Bill) -> dict[str, Decimal]:
    """Units by month, oldest first, ending with this bill."""
    units = {row.month: row.units for row in bill.history if row.units is not None}
    if bill.bill_month and bill.units_consumed is not None:
        units[bill.bill_month] = bill.units_consumed
    return units


def earlier(bill: Bill) -> dict[str, Decimal]:
    return {month: units for month, units in usage(bill).items() if month != bill.bill_month}


def month_cost(bill: Bill) -> Optional[Decimal]:
    """The cost of this month alone: the current bill, plus Total FPA when it is printed separately. No arrears."""
    return None if bill.current_bill is None else bill.current_bill + (bill.total_fpa or 0)


def cost_working(bill: Bill) -> str:
    if bill.total_fpa:
        return (f"{money(month_cost(bill))} (current bill {money(bill.current_bill)} plus Total FPA "
                f"{money(bill.total_fpa)})")
    return f"{money(bill.current_bill)} (current bill)"


def net_metered(bill: Bill) -> bool:
    text = " ".join([bill.net_metering_text or "", *(row.label or "" for row in bill.meter_rows)]).lower()
    return bool(bill.net_metering_text) or "import" in text or "export" in text


def unpaid(bill: Bill) -> list[Month]:
    """Months with a bill to pay and no payment. A blank counts only if other months do print a payment."""
    rows = [row for row in bill.history if row.billed is not None and row.billed > 0]
    if not any(row.payment for row in rows):
        return []
    return [row for row in rows if not row.payment]


# ---------- the twelve questions ----------

def connection_type(bill: Bill) -> str:
    if net_metered(bill):
        signs = []
        if bill.net_metering_text:
            signs.append(f"it prints \"{bill.net_metering_text.strip(chr(34))}\"")
        if any("import" in (row.label or "").lower() for row in bill.meter_rows):
            signs.append("the meter section has separate import energy readings")
        if bill.arrears is not None and bill.arrears < 0:
            signs.append(f"the account carries a credit of {money(-bill.arrears)}")
        return f"This is a net-metered (solar) connection. The bill shows it because {listed(signs)}."
    rows = len(bill.meter_rows)
    meter = ("one meter reading row for units used" if rows == 1 else
             f"{rows} meter rows ({listed([r.label for r in bill.meter_rows])}), both for units used"
             if rows == 2 and all(r.label for r in bill.meter_rows) else "only readings for units used")
    text = ("This looks like a standard connection, not a net-metered (solar) one. The bill has no net metering label, "
            f"no import or export readings and no net metering credit. It shows {meter}")
    return text + (f", on tariff {bill.tariff}." if bill.tariff else ".")


def highest_month(bill: Bill) -> str:
    units, past = usage(bill), earlier(bill)
    if len(past) < 6:
        return NO_HISTORY
    top = max(past, key=past.get)
    answer = (f"{name(top)} was the highest, with {num(past[top])} units. This is from the {len(past)} months before "
              f"this bill, {name(min(past))} to {name(max(past))}.")
    if bill.bill_month in units:
        current = units[bill.bill_month]
        recent = {m: u for m, u in units.items() if m > shift(bill.bill_month, -12)}
        top_recent = max(recent, key=recent.get)
        if top_recent != top:
            answer += (f" If you count this bill as one of the 12 months ({name(min(recent))} to {name(max(recent))}), "
                       f"the highest is {name(top_recent)} with {num(recent[top_recent])} units.")
        else:
            answer += f" This bill's month, {name(bill.bill_month)}, was lower, at {num(current)} units."
    return answer


def fuel_adjustment(bill: Bill) -> str:
    lines = [line for line in bill.charges if line.type == "fpa"]
    amount = sum(line.amount for line in lines) if lines else bill.total_fpa
    if amount is None:
        return "The bill does not show a fuel adjustment (FPA or FCA) amount, so I can't tell you one."
    label = "FCA" if any("fca" in line.label.lower() for line in lines) else "FPA"
    what = "credited" if amount < 0 else "being charged"
    if bill.fpa_month:
        when = f"for the units you used in {name(bill.fpa_month)}, not for this month's units"
    else:
        when = "but I can't read which month it is for"
    answer = f"You are {what} {money(abs(amount))} as fuel adjustment ({label}), {when}."
    if bill.fpa_units and bill.fpa_rate:
        answer += f" The bill applies it to {num(bill.fpa_units, 2)} units at a rate of {bill.fpa_rate} per unit."
    elif bill.fpa_units:
        answer += f" The bill applies it to {num(bill.fpa_units, 2)} units."
    elif bill.fpa_rate:
        answer += f" The printed rate is {bill.fpa_rate} per unit."
    if lines and bill.total_fpa:
        on_fpa = [line for line in bill.taxes if "fpa" in line.label.lower()]
        extra = f" ({listed([f'{line.label} {money(line.amount)}' for line in on_fpa])})" if on_fpa else ""
        answer += f" With the taxes on it{extra}, the Total FPA printed on the bill is {money(bill.total_fpa)}."
    elif not lines:
        answer += " This is the Total FPA line, which the bill adds on top of the current bill amount."
    return answer


def late_payment(bill: Bill) -> str:
    within, fees, totals = bill.payable_within_due_date, bill.late_surcharges, bill.late_payables
    if within is not None and within <= 0:
        state = f"in credit by {money(-within)}" if within < 0 else "PKR 0 to pay"
        return (f"No late payment surcharge would be added. This bill is {state}, and the late payment surcharge "
                "printed on it is 0.")
    if not fees or within is None:
        return "The late payment surcharge can't be read on this bill, so I can't say what would be added."
    due = f" by the due date, {day(bill.due_date)}" if bill.due_date else " by the due date"
    answer = f"If you don't pay {money(within)}{due}, a late payment surcharge is added."
    if len(fees) == 1:
        total = f", making the total {money(totals[0])}" if totals else ""
        return f"{answer} The bill shows {money(fees[0])}{total}."
    if bill.late_until:
        first, second = f"If you pay late but up to {day(bill.late_until)}", "After that date"
    else:
        first, second = "In the first late period", "After that period"
    ends = [f", so you pay {money(total)}" for total in totals] if len(totals) == 2 else ["", ""]
    answer += f" {first}, it is {money(fees[0])}{ends[0]}. {second}, it is {money(fees[1])} in total{ends[1]}."
    if not bill.late_until:
        answer += " The cut-off date between the two periods is not printed clearly on this bill."
    if bill.paid_stamp_amount:
        answer += (f" The bill carries a PAID stamp for {money(bill.paid_stamp_amount)}, so this may no longer apply.")
    return answer


def same_month_last_year(bill: Bill) -> str:
    units = usage(bill)
    before = shift(bill.bill_month, -12) if bill.bill_month else None
    if before not in units or bill.bill_month not in units:
        return ("The bill does not show readable units for both this month and the same month last year, "
                "so I can't compare them.")
    now, then = units[bill.bill_month], units[before]
    figures = f"{name(bill.bill_month)} shows {num(now)} units and {name(before)} shows {num(then)}"
    if now == then:
        return f"No, your usage is the same. {figures}."
    change = f"{num(abs(now - then))} units" + (f", or about {percent(now - then, then)}" if then > 0 else "")
    lead, way = ("Yes, you are using more", "up") if now > then else ("No, you are using fewer units", "down")
    return f"{lead}. {figures}, so usage is {way} by {change}."


def average_usage(bill: Bill) -> str:
    past = earlier(bill)
    if len(past) < 6:
        return NO_HISTORY
    total = sum(past.values())
    mean = total / len(past)
    answer = (f"Your average is about {num(mean)} units a month. That is {num(total)} units over the {len(past)} months "
              f"before this bill ({name(min(past))} to {name(max(past))}), divided by {len(past)}.")
    now = bill.units_consumed
    if now is None:
        return answer + " This month's units are not printed as one figure, so I can't compare them."
    gap = now - mean
    if abs(gap) < Decimal("0.05"):
        return answer + f" This month's {num(now)} units are the same as the average."
    way = "above" if gap > 0 else "below"
    share = f", or about {percent(gap, mean)}" if mean > 0 else ""
    everything = (total + now) / (len(past) + 1)
    return answer + (f" This month's {num(now)} units are {num(abs(gap))} units{share}, {way} the average. "
                     f"If this month is counted too, the average is about {num(everything)} units.")


def summer_and_winter(bill: Bill) -> str:
    units = usage(bill)

    def latest(numbers) -> Optional[list[str]]:
        months = [max((m for m in units if int(m[5:]) == n), default=None) for n in numbers]
        return None if None in months else months

    summer, winter = latest(SUMMER), latest(WINTER)
    if not summer or not winter:
        return ("The bill does not show readable units for every month from June to August and December to February, "
                "so I can't compare summer with winter.")
    warm, cold = sum(units[m] for m in summer), sum(units[m] for m in winter)
    show = lambda months: ", ".join(f"{name(m)} {num(units[m])}" for m in months)
    more = "more" if warm >= cold else "fewer"
    answer = (f"You used {num(abs(warm - cold))} {more} units in summer than in winter, or about "
              f"{num(abs(warm - cold) / 3)} {more} a month. Summer total: {num(warm)} units ({show(summer)}). "
              f"Winter total: {num(cold)} units ({show(winter)}).")
    if cold > 0 and warm / cold >= Decimal("1.1"):
        answer += f" Summer use is about {num(warm / cold)} times winter use."
    repeated = [m for m in summer + winter if shift(m, -12) in units]
    if repeated:
        answer += f" {listed([name(shift(m, -12)) for m in repeated])} is also on the bill; I used the latest one."
    return answer


def payment_record(bill: Bill) -> str:
    rows = [row for row in bill.history if row.billed is not None]
    if not rows:
        return "The bill does not show a payment history that can be read, so I can't tell whether each bill was paid."
    owed = [row for row in rows if row.billed > 0]
    if not owed or not any(row.payment for row in owed):
        if not owed:
            return (f"No payments are printed for the {len(rows)} months shown, but every bill amount is a credit or "
                    "zero, so there was nothing to pay.")
        return f"The bill shows no payment against any of the {len(owed)} months with an amount to pay."
    missed = unpaid(bill)
    short = [row for row in owed if row.payment and row.billed - row.payment > 1]
    over = [row for row in owed if row.payment and row.payment - row.billed > 1]
    paid = len(owed) - len(missed) - len(short)
    span = f"{name(rows[0].month)} to {name(rows[-1].month)}"
    if missed or short:
        answer = f"No, not every bill. Of the {len(owed)} bills shown from {span}, {paid} were paid in full."
        if missed:
            answer += (f" No payment is shown for {listed([f'{name(r.month)} ({money(r.billed)})' for r in missed])}.")
        if short:
            answer += " Less than the bill was paid in " + listed(
                [f"{name(r.month)} ({money(r.payment)} of {money(r.billed)})" for r in short]) + "."
    elif len(rows) < 12:
        answer = f"Yes, for the {len(owed)} months shown ({span}): each has a payment covering the full bill."
    else:
        answer = f"Yes. All {len(owed)} bills shown from {span} have a payment covering the full amount."
    if len(rows) < 12:
        answer += (f" This bill prints payments for only {len(rows)} months, not 12, so I can't confirm the rest. Shown: "
                   + "; ".join(f"{name(r.month)} billed {money(r.billed)}, paid {money(r.payment or Decimal(0))}"
                               for r in rows) + ".")
    if over:
        answer += " You paid more than the billed amount in " + listed(
            [f"{name(r.month)} ({money(r.payment)} against {money(r.billed)})" for r in over]) + "."
    credit = [row for row in rows if row.billed <= 0]
    if credit:
        answer += " " + listed([name(r.month) + (f" (a credit of {money(-r.billed)})" if r.billed else "") for r in credit]
                               ) + " had nothing to pay."
    if bill.arrears is not None and bill.arrears > 1:
        answer += f" This bill carries {money(bill.arrears)} in unpaid arrears."
    elif missed and bill.arrears is not None:
        answer += (f" This bill shows arrears of {money(bill.arrears)}, so no unpaid amount is listed as carried "
                   "forward.")
    if bill.paid_stamp_amount:
        answer += f" This month's bill is stamped as paid ({money(bill.paid_stamp_amount)})."
    return answer


def recent_trend(bill: Bill) -> str:
    units = usage(bill)
    months = sorted(units)[-3:]
    if len(months) < 3 or months[0] != shift(months[-1], -2):
        return NO_HISTORY
    a, b, c = (units[m] for m in months)
    figures = f"{name(months[0])} {num(a)}, {name(months[1])} {num(b)} and {name(months[2])} {num(c)} units"
    change = c - a
    size = f"{num(abs(change))} units" + (f", or about {percent(change, a)}" if a > 0 else "")
    if change == 0:
        overall = "Overall there is no change from the first of these months to the last."
    else:
        overall = f"From the first of these months to the last, usage is {'up' if change > 0 else 'down'} by {size}."
    if a < b < c:
        lead = "They have gone up each month."
    elif a > b > c:
        lead = "They have gone down each month."
    else:
        turn = "went up and then came down" if b > a else "went down and then came up" if b < a else "stayed level first"
        lead = f"They {turn}, and are {'higher' if change > 0 else 'lower' if change < 0 else 'the same'} overall."
    which = "including this bill" if months[-1] == bill.bill_month else "the latest three months printed"
    return f"{lead} The last 3 months, {which}, are {figures}. {overall}"


def next_month_units(bill: Bill) -> str:
    units = usage(bill)
    if not bill.bill_month or bill.bill_month not in units:
        return NO_HISTORY
    coming = shift(bill.bill_month, 1)
    before, recent = shift(coming, -12), sorted(units)[-3:]
    if before not in units or len(units) < 6:
        return NO_HISTORY
    level = sum(units[m] for m in recent) / 3
    estimate = (level + units[before]) / 2
    low, high = sorted((level, units[before]))
    return (f"Estimate: about {num(estimate, 0)} units in {name(coming)}. It is the midpoint of two figures on the bill: "
            f"your units in the same month last year ({name(before)}, {num(units[before])}) and your average over the "
            f"last 3 months ({num(level)}, from {listed([f'{name(m)} {num(units[m])}' for m in recent])}). "
            f"A likely range is {num(low, 0)} to {num(high, 0)} units. Actual use depends on the weather and on what you "
            "run.")


def monthly_budget(bill: Bill) -> str:
    rows = [row for row in bill.history if row.billed is not None]
    if len(rows) >= 11:
        total = sum(row.billed for row in rows)
        mean = total / len(rows)
        if mean <= 0:
            return (f"You would not need to set anything aside. The {len(rows)} bills shown average {about(mean)}, which "
                    "means the account has been in credit.")
        answer = (f"Estimate: set aside about {about(mean)} a month. That is the total of the {len(rows)} monthly bills "
                  f"shown ({name(rows[0].month)} to {name(rows[-1].month)}), {money(total)}, divided by {len(rows)}.")
        if missed := unpaid(bill):
            paid = sum(row.payment or 0 for row in rows)
            left = max(bill.arrears or Decimal(0), Decimal(0))
            answer += (f" This may be too high, because {len(missed)} of these bills {'shows' if len(missed) == 1 else 'show'} no payment and an unpaid amount "
                       "can be carried into the next bill and counted twice. Using what was paid "
                       f"({money(paid)}) plus the arrears still owed ({money(left)}), it is about "
                       f"{about((paid + left) / len(rows))} a month.")
        cost = month_cost(bill)
        if cost is not None:
            answer += f" For comparison, this month alone cost {money(cost)}."
        return answer
    # Only a few billed amounts are printed, so use the average cost per unit of those months.
    units = usage(bill)
    known = {row.month: row.billed for row in rows if row.month in units}
    if month_cost(bill) is not None and bill.bill_month in units:
        known[bill.bill_month] = month_cost(bill)
    year = {m: u for m, u in units.items() if bill.bill_month and m > shift(bill.bill_month, -12)}
    used = sum(units[m] for m in known)
    if len(known) < 2 or len(year) < 12 or used <= 0:
        return "The bill does not show enough billed amounts to estimate a yearly cost, so I can't suggest a figure."
    rate, mean = sum(known.values()) / used, sum(year.values()) / len(year)
    answer = (f"Estimate: set aside about {about(rate * mean)} a month. The bill prints amounts for only {len(known)} "
              f"months ({listed([f'{name(m)} {money(v)}' for m, v in sorted(known.items())])}), so I can't average 12 "
              f"bills. Those months cost {money(sum(known.values()))} for {num(used)} units, about {money(rate)} per unit. "
              f"Your average over the last 12 months is {num(mean)} units a month, so {num(mean)} x {money(rate)} is about "
              f"{about(rate * mean)}.")
    if bill.payable_within_due_date is not None and bill.payable_within_due_date <= 0 and net_metered(bill):
        answer += " This is before any net metering credit. With that credit, this bill has nothing to pay."
    return answer


def cost_of_last_month(bill: Bill) -> str:
    units, cost = usage(bill), month_cost(bill)
    last = shift(bill.bill_month, -1) if bill.bill_month else None
    now = bill.units_consumed
    if last not in units or cost is None or not now or now <= 0 or units[last] <= 0:
        return "The bill does not show the figures needed (last month's units and this month's cost), so I can't estimate it."
    rate = cost / now
    answer = (f"Estimate: about {about(rate * units[last])}. Last month ({name(last)}) you used {num(units[last])} units. "
              f"This month cost {cost_working(bill)} for {num(now)} units, about {money(rate)} per unit including taxes, "
              f"so {num(units[last])} x {money(rate)} is about {about(rate * units[last])}.")
    billed = next((row.billed for row in bill.history if row.month == last), None)
    if billed is not None and billed > 0:
        answer += f" For comparison, the bill printed for {name(last)} was {money(billed)}"
        answer += ", which may include unpaid amounts from before." if unpaid(bill) else "."
    if bill.arrears is not None and abs(bill.arrears) > 1:
        kind = "arrears" if bill.arrears > 0 else "credit"
        answer += f" The estimate leaves out the {kind} of {money(abs(bill.arrears))} on this bill."
    return answer + (f" If you mean this bill's {num(now)} units, the cost would be about the same as now, {money(cost)}. "
                     "The rate per unit can change with usage, so treat this as rough.")


INTENTS: dict[str, tuple[str, Callable[[Bill], str]]] = {
    "connection_type": ("Is this a net-metered (solar) connection or a standard connection? How did you tell?",
                        connection_type),
    "highest_month": ("Which month in the last 12 months had the highest units consumed?", highest_month),
    "fuel_adjustment": ("How much fuel adjustment am I being charged (shown as FPA or FCA on the bill), and for which "
                        "month?", fuel_adjustment),
    "late_payment": ("If I don't pay on time, what late payment surcharges will be added?", late_payment),
    "same_month_last_year": ("Am I consuming more units than in the same month last year?", same_month_last_year),
    "average_usage": ("What are my average monthly units consumed, and how does this month compare?", average_usage),
    "summer_and_winter": ("How many more units do I consume in summer (June-August) than in winter "
                          "(December-February)?", summer_and_winter),
    "payment_record": ("Looking at the payments for the 12 months shown on the bill, have I been paying every bill?",
                       payment_record),
    "recent_trend": ("Have my units consumed gone up or down over the last 3 months?", recent_trend),
    "next_month_units": ("Based on the 12 months trend, how many units should I expect to consume next month?",
                         next_month_units),
    "monthly_budget": ("If I wanted to spread my electricity cost evenly across the year, how much should I set aside "
                       "each month?", monthly_budget),
    "cost_of_last_month": ("If I consume the same units as last month, what would my bill be roughly?",
                           cost_of_last_month),
}


def worked_figures(bill: Bill) -> dict[str, str]:
    """Extra figures worked out in code, for questions that are not one of the twelve."""
    facts = {}
    cost, now = month_cost(bill), bill.units_consumed
    if bill.total_charges is not None and bill.current_bill:
        facts["charges before taxes"] = (f"{money(bill.total_charges)}, {percent(bill.total_charges, bill.current_bill)} "
                                         f"of the current bill of {money(bill.current_bill)}")
    if bill.total_taxes is not None and bill.current_bill:
        facts["taxes and duties"] = (f"{money(bill.total_taxes)}, {percent(bill.total_taxes, bill.current_bill)} of the "
                                     f"current bill of {money(bill.current_bill)}")
    if cost is not None and now and now > 0:
        facts["cost per unit with taxes (estimate)"] = f"{money(cost / now)}, from {cost_working(bill)} / {num(now)} units"
        if bill.total_charges is not None:
            facts["cost per unit without taxes (estimate)"] = (f"{money(bill.total_charges / now)}, from "
                                                               f"{money(bill.total_charges)} / {num(now)} units")
    if now is not None:
        for month, units in earlier(bill).items():
            gap = now - units
            way = "more" if gap > 0 else "less"
            share = f" ({percent(gap, units)} {way})" if units > 0 else ""
            facts[f"this month compared with {name(month)}"] = (
                f"{num(now)} units now, {num(units)} then: {num(abs(gap))} {way}{share}" if gap else
                f"{num(now)} units in both months")
    for line in bill.charges:
        if bill.total_charges:
            facts[f"share of charges, {line.label} {money(line.amount)}"] = percent(line.amount, bill.total_charges)
    return facts


assert len(MONTHS) == len(NAMES)
