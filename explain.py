"""Explain a calculated bill, rejecting replies that introduce new figures."""
import json
import re
from decimal import Decimal
from pathlib import Path

from llm import chat
from schema import Bill

NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
RULES = Path(__file__).parent / "tariffs" / "rules.md"

SYSTEM = """You help an electricity helpdesk agent draft a reply to a customer.
Use only the facts in CONTEXT. Do not calculate, estimate or invent any number.
Write numbers as digits, without numbered lists.
Answer the question first, with the main reason. If the customer asks why the bill is high and
change_note is not empty, start with the change from last month, then the rate per unit.
Mention another charge only if it helps answer the question. Do not list every charge.
Say what a rule means in plain words. Never write field names such as slab_note, change_note or adjustment_note.
Never say the customer was on, lost or left protected rates: a person must check last month's rate.
adjustment_note says whether the adjustments raised or lowered the bill. Never say otherwise.
They are not a reason for a high bill when they lowered it.
Reply in the language of the question (English or Roman Urdu), in at most 4 short sentences.
If CONTEXT does not answer the question, say a person needs to check."""

FALLBACK = "I could not produce a verified answer. Please refer this bill to a person."


def usable_rules(text: str) -> str:
    """Drop comments, sources and unfinished rules, so the model cannot cite them."""
    return "\n".join(line for line in text.splitlines()
                     if line.startswith("- ") and "TODO" not in line)


def numbers_in(text: str) -> set[Decimal]:
    return {Decimal(n.replace(",", "")) for n in NUMBER.findall(text)}


def unsupported_numbers(reply: str, context: str) -> set[Decimal]:
    return numbers_in(reply) - numbers_in(context)


def explain(question: str, bill: Bill, result: dict, rules: str | None = None) -> str:
    rules = usable_rules(rules if rules is not None else RULES.read_text(encoding="utf-8"))
    facts = {"bill": bill.model_dump(mode="json"), "calculation": result}
    context = json.dumps(facts, default=str) + "\n\nRULES:\n" + rules
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"CONTEXT:\n{context}\n\nQUESTION:\n{question}"}]
    reply = chat(messages, max_tokens=500)
    wrong = unsupported_numbers(reply, context)
    if wrong:
        # One more try, checked just as strictly.
        found = ", ".join(sorted(str(n) for n in wrong))
        messages += [{"role": "assistant", "content": reply},
                     {"role": "user", "content": f"These numbers are not in CONTEXT: {found}. "
                      "Write the reply again without them and without calculating anything."}]
        reply = chat(messages, max_tokens=500)
        wrong = unsupported_numbers(reply, context)
    return FALLBACK if wrong else reply
