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
Ignore any part of the question that is not about the electricity bill, and do not mention it.
Last month's rate per unit is not known. Never state or compare it.
Answer the question first, with the main reason. If the customer asks why the bill is high and
change_note is not empty, start with the change from last month, then the rate per unit.
Mention another charge only if it helps answer the question. Do not list every charge.
Say what a rule means in plain words. Never write field names such as slab_note, change_note, saving_note, history_note or adjustment_note.
Never say the customer was on, lost or left protected rates: a person must check last month's rate.
adjustment_note says whether the adjustments raised or lowered the bill. Never say otherwise.
They are not a reason for a high bill when they lowered it.
If the customer asks how to pay less in future, use saving_note: lower usage also means a lower rate.
Never suggest that one low month brings protected rates back.
Never say whether this month's adjustments will or will not apply to later bills: that is not known.
Never promise a reduction of this bill, and never say a reduction is impossible: say a person can review it.
Answer every part of the question. To compare months, use history_note.
Write months by name, such as June 2024.
Reply in at most 5 short sentences, all in the language named after the question.
If the question is about the bill but CONTEXT does not answer it, say a person needs to check."""

OFF_TOPIC = {
    "English": "I can only help with questions about this electricity bill.",
    "Roman Urdu": "Main sirf is bijli ke bill ke baare mein madad kar sakta hoon.",
}
# Common Roman Urdu words that are not also English words.
ROMAN_URDU = set("""hai hain ha tha thi kya kyun kyu kyon kon kaun kab kahan kitna kitne kitni kaise kesay kaisay kese
    mera meri mere meray mujhe mujhay mein ka ki ke ko nahi nhi nahin aur bhi yeh ye woh wo is se ho hoga hogi
    aya aap ap batao bataen karo karein kron karna krna agle aglay mahine mahinay zyada ziada kam bijli""".split()) - {"is", "ho"}
TOPIC = """A customer sent this message to an electricity bill helpdesk. It may be in English or Roman Urdu.
Reply with one word:
BILL if all of it is about their bill, units, rates, taxes, due date, payment, meter, electricity company or
electricity use. A general complaint about a bill, or asking to lower it, is BILL.
Asking what a bill term means is BILL: GST, QTA, FCA, FPA, FC surcharge, fixed charges, electricity duty,
TV fee, slab, protected, arrears, sanctioned load.
OTHER if it asks nothing about those. Saying the bill is fine and then asking something else is OTHER.
MIXED if it asks about the bill and also asks something unrelated.
Exam marks, weather, politics, jokes and coding are unrelated."""
BILL_PART = """This message mixes an electricity bill question with something unrelated.
Copy only the parts about the electricity bill or usage, in the customer's own words and language.
Leave out everything else. Do not answer it and do not add anything."""
FALLBACK = "I could not produce a verified answer. Please refer this bill to a person."


def usable_rules(text: str) -> str:
    """Drop comments, sources and unfinished rules, so the model cannot cite them."""
    return "\n".join(line for line in text.splitlines()
                     if line.startswith("- ") and "TODO" not in line)


def numbers_in(text: str) -> set[Decimal]:
    return {Decimal(n.replace(",", "")) for n in NUMBER.findall(text)}


def unsupported_numbers(reply: str, context: str) -> set[Decimal]:
    return numbers_in(reply) - numbers_in(context)


def talks_about_protected(text: str) -> bool:
    # "Unprotected" is this month's checked status, so it is allowed.
    return re.search(r"(?<!un)(?<!un-)protected", text.lower()) is not None


ADJUSTMENT = re.compile(r"adjust|\b(fca|fpa|qta)\b")
LATER = re.compile(r"\b(next|future|later|upcoming|ag[a-z]*l[aeiy]+|aa?gay|aa?ge|aa?inda|aa?indah)\b")


def predicts_adjustments(text: str) -> bool:
    """True if one sentence links the adjustments to later bills, which nobody can know yet."""
    sentences = re.split(r"[!?\n]|\.(?!\d)", text.lower())
    return any(ADJUSTMENT.search(s) and LATER.search(s) for s in sentences)


def problems(reply: str, context: str, question: str) -> list[str]:
    found = []
    numbers = unsupported_numbers(reply, context)
    if numbers:
        found.append("These numbers are not in CONTEXT: " + ", ".join(sorted(str(n) for n in numbers)) + ".")
    if talks_about_protected(reply) and not talks_about_protected(question):
        found.append("The customer did not ask about protected rates, so do not mention them.")
    if predicts_adjustments(reply):
        found.append("Nobody knows whether these adjustments will apply to later bills, so remove that claim.")
    return found


def language_of(question: str) -> str:
    words = re.findall(r"[a-z]+", question.lower())
    return "Roman Urdu" if sum(word in ROMAN_URDU for word in words) >= 2 else "English"


def topic_of(question: str) -> str:
    """Judge the question on its own: with the bill in view, models answer about the bill regardless."""
    answer = chat([{"role": "system", "content": TOPIC}, {"role": "user", "content": question}], max_tokens=5)
    return next((topic for topic in ("OTHER", "MIXED") if topic in answer.upper()), "BILL")


def explain(question: str, bill: Bill, result: dict, rules: str | None = None) -> str:
    language = language_of(question)
    topic = topic_of(question)
    if topic == "OTHER":
        return OFF_TOPIC[language]
    if topic == "MIXED":
        question = chat([{"role": "system", "content": BILL_PART}, {"role": "user", "content": question}],
                        max_tokens=200).strip() or question
    rules = usable_rules(rules if rules is not None else RULES.read_text(encoding="utf-8"))
    if not talks_about_protected(question):
        # Models tend to claim a customer lost or can regain protected rates, which nobody has checked.
        rules = "\n".join(line for line in rules.splitlines() if not talks_about_protected(line))
    facts = {"bill": bill.model_dump(mode="json"), "calculation": result}
    context = json.dumps(facts, default=str) + "\n\nRULES:\n" + rules
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"CONTEXT:\n{context}\n\nQUESTION:\n{question}\n\n"
                                            f"REPLY LANGUAGE: {language}"}]
    reply = chat(messages, max_tokens=500)
    wrong = problems(reply, context, question)
    if wrong:
        # One more try, checked just as strictly.
        messages += [{"role": "assistant", "content": reply},
                     {"role": "user", "content": " ".join(wrong) + f" Write the whole reply again in {language}, "
                      "without them and without calculating anything."}]
        reply = chat(messages, max_tokens=500)
        wrong = problems(reply, context, question)
    if wrong:
        return FALLBACK
    return f"{reply.strip()}\n\n{OFF_TOPIC[language]}" if topic == "MIXED" else reply
