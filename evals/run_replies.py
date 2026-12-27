"""Ask the real model the tuning questions that fit two known bills, and check the sources it cites.
Run from the project folder: python evals/run_replies.py [--show]
"""
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import explain  # noqa: E402
from calculator import calculate, tariff_for  # noqa: E402
from search import load_clauses  # noqa: E402
from test_core import june_bill, mepco_bill  # noqa: E402


LINK = re.compile(r"\(<(.+?)>\)")


def main():
    bills = {("2026-05", "MEPCO"): mepco_bill(), ("2025-06", "FESCO"): june_bill(previous_units=149, previous_total="1475")}
    results = {key: calculate(bill, tariff_for(key[0], ROOT / "tariffs")) for key, bill in bills.items()}
    clauses = load_clauses(include_unchecked=True)
    pages = {}
    for clause in clauses:
        for link in LINK.findall(explain.sources([clause])):
            pages.setdefault(link, set()).add(clause["id"])
    explain.load_clauses = lambda include_unchecked=False: clauses
    questions = yaml.safe_load((ROOT / "evals" / "questions.yaml").read_text(encoding="utf-8"))["questions"]
    questions = [q for q in questions if not q.get("held_back") and (q["month"], q["company"]) in bills]

    def ask(q):
        key, start = (q["month"], q["company"]), time.time()
        try:
            reply = explain.explain(q["q"], bills[key], results[key])
        except Exception as error:
            reply = f"ERROR {error!r}"[:200]
        return reply, time.time() - start

    with ThreadPoolExecutor(5) as pool:
        replies = list(pool.map(ask, questions))
    right = wrong = none = refused = errors = 0
    declined = 0
    for q, (reply, seconds) in zip(questions, replies):
        links = LINK.findall(reply)
        ids = set().union(*(pages[link] for link in links)) if links else set()
        if reply.startswith("ERROR"):
            label, errors = "ERROR", errors + 1
        elif reply == explain.FALLBACK:
            label, refused = "REFUSED", refused + 1
        elif not q["want"]:
            label, declined = ("DECLINED", declined + 1) if not links else ("CITED ANYWAY", declined)
        elif ids & set(q["want"]):
            label, right = "RIGHT SOURCE", right + 1
        elif links:
            label, wrong = "OTHER SOURCE", wrong + 1
        else:
            label, none = "NO SOURCE", none + 1
        if "--show" in sys.argv:
            print(f"[{label}] {seconds:.0f}s {q['q']}  want {q['want']}\n    " + reply.replace("\n", "\n    "))
    answerable = sum(bool(q["want"]) for q in questions)
    print(f"\n{answerable} answerable: right source {right}, another source {wrong}, no source {none}. "
          f"{len(questions) - answerable} without an answer: {declined} cited nothing. Refused {refused}, errors {errors}.")


if __name__ == "__main__":
    main()
