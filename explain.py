"""Explain a calculated bill, rejecting replies that introduce new figures."""
import json
import re
from decimal import Decimal
from pathlib import Path

from calculator import adjustment_note, change_note, history_note
from escalate import gap_reasons
from llm import chat
from schema import Bill
from search import covers, load_clauses, search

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
If the customer asks about the fixed charge, use fixed_note and say that it depends on
the slab reached. Never say it is the same however many units are used. Otherwise do not mention the fixed charge.
Say what a rule means in plain words. Never write field names such as slab_note, fixed_note, change_note, saving_note, history_note or adjustment_note.
Never say the customer was on, lost or left protected rates: a person must check last month's rate.
adjustment_note says whether the adjustments raised or lowered the bill. Never say otherwise.
They are not a reason for a high bill when they lowered it.
If the customer asks how to pay less in future, use saving_note: lower usage also means a lower rate.
Never suggest that one low month brings protected rates back.
Never say whether this month's adjustments will or will not apply to later bills: that is not known.
Never promise a reduction of this bill, and never say a reduction is impossible: say a person can review it.
Answer every part of the question. To compare months, use history_note.
If a month the customer asks about could not be read clearly, say so, and still compare the other months asked about.
The last 2 months means last month and two months ago.
If the customer asks about usage in coming months, say it cannot be predicted, then give the units of the coming
months one year ago from history_note as a guide, and say if they were higher or lower than this month.
Never agree with a customer's guess about later usage or weather.
A bill cannot show whether the meter or its reading is right. If the customer asks, say a person needs to check the
meter, and never say that it is or is not faulty.
Write months by name, such as June 2024.
Reply in at most 5 short sentences, all in the language named after the question.
If the question is about the bill but CONTEXT does not answer it, say a person needs to check."""
CITE = """
First match the customer's words to the rules, which list what customers may call each thing, such as "qist".
When you say that one rate applies to all units, that is the slab pricing rule, so end that sentence with its number.
If the question is about how something works and not about the size of this bill, do not explain why the bill is high.
Some RULES are numbered [R1], [R2] and so on. When a sentence uses a numbered one, end that sentence with its number, such as [R2].
Use a rule only if it answers the question, and ignore the others. Never name a law, document or page yourself.
Say only what the rule says. Nobody has checked whether the company followed a rule on this bill, so never say that
what it did is allowed, right or wrong. Tell the customer what the rule gives them, and that a person can check.
A bill does not show whether the customer is on the Active Taxpayers' List, so never say that they are or are not.
CONTEXT is only part of the bill, so never say that something is missing from it or not shown on it.
If no rule answers the question and the bill facts do not either, say a person needs to check."""

UNVERIFIED = """
This bill has NOT been verified. Its figures were read from a photo and may be wrong.
Never say that the bill or a charge is correct, wrong or too much.
If there is no adjustment_note, do not mention adjustments.
Do not tell the customer to check the photo or to add up the charges.
If CONTEXT does not have a figure the customer asks about, say a person needs to check it on the bill.
Use why_not_verified only if the customer asks why the bill needs checking, and put it in plain words."""
NOT_VERIFIED = {
    "English": "Note: this bill has not been verified yet. A person needs to check it.",
    "Roman Urdu": "Note: Is bill ki abhi tasdeeq nahi hui. Aik shakhs ko isay check karna hoga.",
}
OFF_TOPIC = {
    "English": "I can only help with questions about this electricity bill.",
    "Roman Urdu": "Main sirf is bijli ke bill ke baare mein madad kar sakta hoon.",
}
UNCLEAR = {
    "English": "I am not sure what you mean. Are you asking why this bill is high, what a charge means, or how to pay less?",
    "Roman Urdu": "Aap ka sawal samajh nahi aya. Kya aap poochna chahte hain ke bill zyada kyun hai, kisi charge ka "
                  "matlab kya hai, ya bill kam kaise hoga?",
}
# Common Roman Urdu words that are not also English words.
ROMAN_URDU = set("""hai hain ha tha thi kya kyun kyu kyon kon kaun kab kahan kitna kitne kitni kaise kesay kaisay kese
    mera meri mere meray mujhe mujhay mein ka ki ke ko nahi nhi nahin aur bhi yeh ye woh wo is se ho hoga hogi
    aya aap ap batao bataen karo karein kron karna krna agle aglay mahine mahinay zyada ziada kam bijli
    tak par phir agar abhi kab kahin kis jab sab saray koi kuch aik hun hoon hum tum un unka apna apni apne wala wali walay
    sakta sakti sakte lagta lagti lagte laga lagi lage lagay lagega lagegi lagenge milta milti milte mila mile milega milegi
    milenge hota hoti hote hogaya gaya gayi gaye raha rahi rahe diya diye dena deni dene deta dete liya lena liye karna karwana
    karwaun karwa chahiye theek ghalat kharab naya naye purana purane paisa paisay paise rupay qist qisten jama din dino
    tareekh ghar walay""".split()) - {"is", "ho"}
TOPIC = """A customer sent this message to an electricity bill helpdesk. It may be in English or Roman Urdu.
Reply with one word:
BILL if all of it is about their bill, units, rates, taxes, due date, payment, meter, electricity company or
electricity use. Supply cut off or restored, connections, and complaints about the company are BILL. A general complaint about a bill, or asking to lower it, is BILL.
Asking what a bill term means is BILL: GST, QTA, FCA, FPA, FC surcharge, fixed charges, electricity duty,
TV fee, slab, protected, arrears, sanctioned load.
OTHER if it asks nothing about those. Saying the bill is fine and then asking something else is OTHER.
MIXED if it asks about the bill and also asks something unrelated.
UNCLEAR if it mentions the bill but is a joke or makes no sense, such as "is the bill drunk?" or "bill ne khana khaya?",
or if nobody could tell what is being asked. Do not guess what a joke might mean.
Anger, swearing, slang such as "wtf", spelling mistakes and complaints such as "this bill is killing me" are BILL.
Exam marks, weather, politics, jokes and coding are unrelated."""
BILL_PART = """This message mixes an electricity bill question with something unrelated.
Copy only the parts about the electricity bill or usage, in the customer's own words and language.
Leave out everything else. Do not answer it and do not add anything."""
STANDALONE = """A customer is chatting with an electricity bill helpdesk.
Rewrite their NEW MESSAGE so that it makes sense without the earlier chat, in the language named after it.
Name the subject it is still about: the bill, units, a tax, protected rates and so on. Never answer it or add facts.
Examples, after a chat about a high bill: "kyun?" becomes "Mera bill itna zyada kyun aya hai?",
"aur kam kaise hoga?" becomes "Mera bill kam kaise hoga?", and "and last month?" becomes "How was my bill last month?".
After a chat about protected rates: "what if I do it for longer?" becomes "Will I get protected rates if I do it for longer?".
Keep joking or odd words exactly as they are: never turn a joke into a sensible question.
If it names its own subject, or starts a new one such as the weather, return it unchanged. Return only the message."""
REVIEW = """You are the last check before a helpdesk reply about an electricity bill reaches the customer.
Compare REPLY with QUESTION and CONTEXT. CONTEXT holds the only known facts.
Answer FAIL if any of these is true:
- QUESTION is a joke or makes no sense, and REPLY answers it as if it were serious.
- REPLY does not answer what was asked.
- REPLY says something about this bill, a charge or a rule that CONTEXT contradicts or does not contain, such as
  mixing up two months, a wrong reason, or saying a charge raised the bill when it lowered it.
- REPLY says the meter or its reading is right, wrong, faulty or not faulty. A bill cannot show that.
- REPLY marks a sentence with a rule number such as [R2], and that rule does not say it or is about something else.
- REPLY says that what the company did on this bill is allowed, right or wrong.
- REPLY says how a rule, right or procedure works and no rule in CONTEXT says so.
- REPLY promises a refund or reduction, or is rude.
- CONTEXT has why_not_verified, and REPLY calls the bill or a charge correct or wrong.
Explaining how to have a meter checked, from a rule, is fine. Facts about this bill need no rule number.
Otherwise answer PASS. Saying that a person needs to check is a proper answer. Leaving out other charges, short
wording, and the language or spelling used are not reasons to fail. Do not redo the arithmetic.
Reply with PASS, or with FAIL: and one short reason."""
THANKS = re.compile(r"\W*((ok(ay)?|theek hai|acha|great)\W+)?(thanks?( you)?( so much| a lot)?|thx|shukriya|shukria|bohat shukriya|meherbani)\W*",
                    re.IGNORECASE)
WELCOME = "You're welcome. Is there anything else about this bill?"
SOURCE = "Source:"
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


ON_LIST = re.compile(r"\b(is|are|isn't|aren't) (not )?(on|in)\b|\b(list|naam)\b.*\b(nahi|nahin|shamil|mojood|maujood)\b")


def claims_taxpayer_status(text: str) -> bool:
    """True if a sentence says the customer is or is not on the taxpayers' list, which no bill shows."""
    sentences = re.split(r"[!?\n]|\.(?!\d)", text.lower().replace("\u2019", "'"))
    return any("taxpayer" in s and ON_LIST.search(s) and not re.search(r"\b(if|whether|unless|agar|whose|jin|jis)\b", s)
               for s in sentences)


SAME_FIXED_CHARGE = re.compile(r"(\bnot|n't) (depend|change|vary|based)\b.{0,40}\b(units?|usage|slab)\b|\bregardless of\b.{0,30}\b(units?|usage|slab)\b"
                               r"|\b(units?|slab)\b.{0,30}\b(par|pe) (depend|munhasir) nah?i"
                               r"|\bna(hi)? ke (units?|usage|istemal|slab)\b|\bchahe\b.{0,30}\b(usage|units?|istemal)\b.{0,20}\bkam\b.{0,20}\bzyada\b")


def misstates_fixed_charge(text: str) -> bool:
    """True if a reply says the fixed charge is the same whatever the usage. It rises with the slab."""
    return "fixed" in text.lower() and SAME_FIXED_CHARGE.search(text.lower().replace("\u2019", "'")) is not None


VERDICT = re.compile(r"\b(this|that|which|it|yeh|ye) (is|was|bilkul )?\s*(not )?(allowed|permitted|legal|illegal|jaiz|ghalat hai)\b"
                     r"|\bwhat the rules? (allows?|permits?)\b")
SCALED = re.compile(r"\bunits (were|have been|got) (scaled|split|adjusted|moved)\b|\bextra units (were )?moved\b")


def judges_the_company(text: str) -> bool:
    """True if a reply rules on what the company did, or says a late reading was corrected. Nobody has checked either."""
    return any((VERDICT.search(s) and not re.search(r"\b(if|whether|agar)\b", s)) or SCALED.search(s)
               for s in re.split(r"[!?\n]|\.(?!\d)", text.lower()))


SENTENCE = re.compile(r"(?:[^.!?\n]|\.(?=\d))+[.!?\n]*\s*")


def without_predictions(reply: str) -> str:
    """Drop sentences that guess at later adjustments. Asking the model again often repeats them."""
    return "".join(s for s in SENTENCE.findall(reply) if not predicts_adjustments(s)).strip()


MARK = re.compile(r"\s*\[(R\d+(?:\s*,\s*R\d+)*)\]")


def cited(reply: str) -> list[int]:
    """The rule numbers a reply uses, in the order they appear."""
    return list(dict.fromkeys(int(n) for mark in MARK.findall(reply) for n in re.findall(r"\d+", mark)))


FIELD = re.compile(r"\s*[\[(]\w+_\w+[\])]")


def unmarked(text: str) -> str:
    """Drop rule numbers, and names of internal fields that a model cites as if they were rules."""
    return FIELD.sub("", MARK.sub("", text))


def sources(clauses: list[dict]) -> str:
    """Links written by code from the clause file, so the model cannot make one up."""
    pages = {}
    for clause in clauses:
        document = clause["document"]
        pages.setdefault((document["title"], document["url"]), set()).add(clause.get("page"))
    lines = []
    for (title, url), found in pages.items():
        links = [f"[page {page}](<{url}#page={page}>)" for page in sorted(page for page in found if page)]
        lines.append(f"{title}, " + ", ".join(links) if links else f"[{title}](<{url}>)")
    return f"{SOURCE} " + " · ".join(lines) if lines else ""


def find_clauses(question: str, bill: Bill) -> list[dict]:
    clauses = load_clauses()
    if not clauses or not bill.billing_month:
        return []
    for method in ("reranked", "both", "keywords"):
        try:
            return [clause for clause, _ in search(question, bill.billing_month, bill.company, clauses, method)]
        except Exception:
            # A search service is down. The next method needs less, and the reply is checked either way.
            if method == "keywords":
                raise


def with_slab_rule(clauses: list[dict], bill: Bill) -> list[dict]:
    """Add the slab rule if the search missed it. It priced the bill, and "why is it high?" shares no words with it."""
    if any(clause.get("id") == "slab-benefit" for clause in clauses):
        return clauses
    return clauses + [clause for clause in load_clauses() if clause.get("id") == "slab-benefit"
                      and bill.billing_month and covers(clause, bill.billing_month, bill.company)]


def allowed_clauses(clauses: list[dict], question: str) -> list[dict]:
    """Hide what models bring up unasked and get wrong: protected rates, fixed charge and income tax."""
    clauses = [c for c in clauses if not c["topic"].lower().startswith(left_out(question))]
    if talks_about_protected(question):
        return clauses
    kept = []
    for clause in clauses:
        text = "".join(s for s in SENTENCE.findall(clause["text"]) if not talks_about_protected(s)).strip()
        if text and not talks_about_protected(clause["topic"]):
            kept.append({**clause, "text": text})
    return kept


def problems(reply: str, context: str, question: str, rules: int = 0) -> list[str]:
    found = [] if unmarked(reply).strip() else ["The reply is empty."]
    if any(not 1 <= n <= rules for n in cited(reply)):
        found.append(f"Only rules [R1] to [R{rules}] exist." if rules else "There are no numbered rules, so do not cite any.")
    reply, context = unmarked(reply), unmarked(context)
    numbers = unsupported_numbers(reply, context)
    if numbers:
        found.append("These numbers are not in CONTEXT: " + ", ".join(sorted(str(n) for n in numbers)) + ".")
    if talks_about_protected(reply) and not talks_about_protected(question):
        found.append("The customer did not ask about protected rates, so do not mention them.")
    if predicts_adjustments(reply):
        found.append("Nobody knows whether these adjustments will apply to later bills, so remove that claim.")
    if re.search(r"\b(CONTEXT|RULES?|[a-z]+_note)\b", reply):
        found.append("The customer cannot see CONTEXT, RULES or field names, so do not mention them.")
    if misstates_fixed_charge(reply):
        found.append("The fixed charge does depend on the slab reached, so correct that.")
    if judges_the_company(reply) and '"pro_rata": true' not in context:
        found.append("Nobody has checked what the company did. Say what the rule gives the customer, starting with 'If', "
                     "and that a person can check. Do not say it is allowed or that units were scaled back.")
    if claims_taxpayer_status(reply):
        found.append("The bill does not show whether the customer is on the Active Taxpayers' List: say a person can check.")
    return found


def review(reply: str, context: str, question: str) -> str:
    """Have the finished reply checked separately. Returns the reason to refuse it, or nothing if it passed."""
    verdict = chat([{"role": "system", "content": REVIEW},
                    {"role": "user", "content": f"CONTEXT:\n{context}\n\nQUESTION:\n{question}\n\nREPLY:\n{reply}"}],
                   max_tokens=80).strip()
    # Anything but a clear pass counts as a failure.
    return "" if re.match(r"\W*PASS\b", verdict) else f"A reviewer refused the reply. {verdict[:300]}"


def refused(reply: str, context: str, question: str, rules: int = 0) -> list[str]:
    """Every check a reply must pass before anyone sees it. The model is asked only once the code finds nothing."""
    found = problems(reply, context, question, rules)
    if not found:
        found = [reason for reason in [review(reply, context, question)] if reason]
    return found


def language_of(question: str) -> str:
    words = re.findall(r"[a-z]+", question.lower())
    return "Roman Urdu" if sum(word in ROMAN_URDU for word in words) >= 2 else "English"


def topic_of(question: str) -> str:
    """Judge the question on its own: with the bill in view, models answer about the bill regardless."""
    answer = chat([{"role": "system", "content": TOPIC}, {"role": "user", "content": question}], max_tokens=5)
    return next((topic for topic in ("OTHER", "MIXED", "UNCLEAR") if topic in answer.upper()), "BILL")


def standalone(question: str, earlier: list[tuple[str, str]]) -> str:
    """Fill in what a follow-up such as "why?" refers to, so it can be sorted and checked like any question."""
    if not earlier:
        return question
    # A follow-up can be one word, so one Roman Urdu word is enough here.
    urdu = any(word in ROMAN_URDU for word in re.findall(r"[a-z]+", question.lower()))
    notes = (*NOT_VERIFIED.values(), *OFF_TOPIC.values())
    lines = []
    for asked, reply in earlier[-3:]:
        for note in notes:
            reply = reply.replace(note, "")
        reply = reply.split(f"\n\n{SOURCE}")[0]
        lines += [f"Customer: {asked}", f"Helpdesk: {reply.strip()}"]
    return chat([{"role": "system", "content": STANDALONE},
                 {"role": "user", "content": "EARLIER CHAT:\n" + "\n".join(lines) + f"\n\nNEW MESSAGE:\n{question}"
                                             f"\n\nLANGUAGE: {'Roman Urdu' if urdu else 'English'}"}],
                max_tokens=200).strip() or question


# Models bring these up unasked and then get them wrong, so they see them only when the question is about them.
ONLY_IF_ASKED = {"fixed charge": re.compile(r"fix"), "income tax": re.compile(r"tax|filer|list")}


def left_out(question: str) -> tuple[str, ...]:
    return tuple(topic for topic, asked in ONLY_IF_ASKED.items() if not asked.search(question.lower()))


def unverified_facts(bill: Bill, result: dict | None, reasons: list[str]) -> dict:
    """What a reply may use when the bill is referred. Figures known to be doubtful are left out."""
    read = bill.model_dump(mode="json")
    facts = {"bill_as_read": read, "why_not_verified": reasons,
             "change_note": change_note(bill), "history_note": history_note(bill)}
    gap = gap_reasons(bill)
    if gap:
        # Some charge was misread and nobody knows which, but the official rates for these units still hold.
        read.pop("printed")
        facts["why_not_verified"] = [r for r in reasons if r not in gap] + ["Some charges could not be read clearly."]
        if result:
            facts.update({name: result[name] for name in
                          ("slab_note", "fixed_note", "change_note", "saving_note", "adjustment_note")})
    elif None not in (bill.printed.fca, bill.printed.qta):
        facts["adjustment_note"] = adjustment_note(bill.printed.fca, bill.printed.qta)
    return facts


def explain(question: str, bill: Bill, result: dict | None, rules: str | None = None,
            reasons: list[str] | None = None, earlier: list[tuple[str, str]] | None = None) -> str:
    """reasons says why the bill is referred. With it, the reply is limited and marked as not verified.
    earlier holds the questions and replies so far, so that follow-ups work."""
    if THANKS.fullmatch(question):
        return WELCOME
    question = standalone(question, earlier or [])
    language = language_of(question)
    topic = topic_of(question)
    if topic == "OTHER":
        return OFF_TOPIC[language]
    if topic == "UNCLEAR":
        return UNCLEAR[language]
    if topic == "MIXED":
        question = chat([{"role": "system", "content": BILL_PART}, {"role": "user", "content": question}],
                        max_tokens=200).strip() or question
    clauses = [] if rules is not None else find_clauses(question, bill)
    if rules is None and result and not reasons and not bill.protected:
        clauses = with_slab_rule(clauses, bill)
    clauses = allowed_clauses(clauses, question)
    rules = usable_rules(rules if rules is not None else RULES.read_text(encoding="utf-8"))
    if not talks_about_protected(question):
        # Models tend to claim a customer lost or can regain protected rates, which nobody has checked.
        rules = "\n".join(line for line in rules.splitlines() if not talks_about_protected(line))
    skip = left_out(question)
    rules = "\n".join(line for line in rules.splitlines() if not line.lower().startswith(tuple(f"- {t}" for t in skip)))
    if clauses:
        numbered = "\n".join(f"[R{n}] {clause['topic']} (customers may say: {', '.join(clause['also'])}): {clause['text']}"
                             for n, clause in enumerate(clauses, 1))
        # Until every clause is checked, the older rules still cover the topics that are waiting.
        rules = numbered if len(load_clauses()) == len(load_clauses(include_unchecked=True)) else f"{numbered}\n{rules}"
    if result and "fixed charge" in skip:
        result = {**result, "fixed_note": ""}
    facts = (unverified_facts(bill, result, reasons) if reasons
             else {"bill": bill.model_dump(mode="json"), "calculation": result})
    for flag in ("pro_rata", "solar_net_metering"):
        # "false" only means nobody marked it, but models read it as something that was checked.
        if not getattr(bill, flag):
            facts["bill_as_read" if reasons else "bill"].pop(flag)
    context = json.dumps(facts, default=str) + "\n\nRULES:\n" + rules
    messages = [{"role": "system", "content": SYSTEM + (CITE if clauses else "") + (UNVERIFIED if reasons else "")},
                {"role": "user", "content": f"CONTEXT:\n{context}\n\nQUESTION:\n{question}\n\n"
                                            f"REPLY LANGUAGE: {language}"}]
    reply = without_predictions(chat(messages, max_tokens=500))
    wrong = refused(reply, context, question, len(clauses))
    if wrong:
        # One more try, checked just as strictly.
        messages += [{"role": "assistant", "content": reply},
                     {"role": "user", "content": " ".join(wrong) + f" Write the whole reply again in {language}, "
                      "without them and without calculating anything."}]
        reply = without_predictions(chat(messages, max_tokens=500))
        wrong = refused(reply, context, question, len(clauses))
    if wrong:
        return FALLBACK
    source = sources([clauses[n - 1] for n in cited(reply)])
    reply = unmarked(reply)
    if reasons:
        reply = f"{reply.strip()}\n\n{NOT_VERIFIED[language]}"
    if topic == "MIXED":
        reply = f"{reply.strip()}\n\n{OFF_TOPIC[language]}"
    return f"{reply.strip()}\n\n{source}" if source else reply
