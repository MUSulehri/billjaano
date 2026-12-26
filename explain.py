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
Write numbers as digits, without numbered lists. Name the rule you rely on.
Reply in the language of the question (English or Roman Urdu), in at most 6 sentences.
If CONTEXT does not answer the question, say a person needs to check."""

FALLBACK = "I could not produce a verified answer. Please refer this bill to a person."


def numbers_in(text: str) -> set[Decimal]:
    return {Decimal(n.replace(",", "")) for n in NUMBER.findall(text)}


def unsupported_numbers(reply: str, context: str) -> set[Decimal]:
    return numbers_in(reply) - numbers_in(context)


def explain(question: str, bill: Bill, result: dict, rules: str | None = None) -> str:
    rules = rules if rules is not None else RULES.read_text(encoding="utf-8")
    facts = {"bill": bill.model_dump(mode="json"), "calculation": result}
    context = json.dumps(facts, default=str) + "\n\nRULES:\n" + rules
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"CONTEXT:\n{context}\n\nQUESTION:\n{question}"}]
    reply = chat(messages, max_tokens=500)
    return FALLBACK if unsupported_numbers(reply, context) else reply
