"""Score the clause search. Run from the project folder: python evals/run_search.py

Uses the 70 tuning questions and the saved vectors. --database uses Postgres for the vectors instead. --final uses the 30 held-back ones instead: run it once, when the method is chosen.
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import llm  # noqa: E402
from search import METHODS, clause_vectors, load_clauses, search, searchable  # noqa: E402


def until_answered(call, tries=6):
    """The hosted services hang now and then. A question must not count as missed because of that."""
    for left in range(tries - 1, -1, -1):
        try:
            return call()
        except RuntimeError:
            if not left:
                raise
            time.sleep(2)


def main():
    final = "--final" in sys.argv
    asked, answered = [], []
    if "--database" in sys.argv:
        real = db.similarities

        def counted(keys, vector):
            asked.append(1)
            found = real(keys, vector)
            answered.extend([1] * (found is not None))
            return found
        db.similarities = counted
    else:
        db.address = lambda: None
    questions = yaml.safe_load((ROOT / "evals" / "questions.yaml").read_text(encoding="utf-8"))["questions"]
    questions = [q for q in questions if q.get("held_back", False) == final]
    clauses = load_clauses(include_unchecked=True)
    unchecked = sum(not clause["checked"] for clause in clauses)
    print(f"{len(questions)} {'held-back' if final else 'tuning'} questions, {len(clauses)} clauses"
          + (f". {unchecked} are not checked yet, so these scores are provisional." if unchecked else "."))
    clause_vectors([searchable(clause) for clause in clauses])
    vectors = until_answered(lambda: llm.embed([q["q"] for q in questions]))
    answerable = [i for i, q in enumerate(questions) if q["want"]]
    print(f"{'method':<10} first  top 3  top 5   English  Roman Urdu  Urdu (top 5)")
    for method in METHODS:
        def places(i):
            q = questions[i]
            found = until_answered(lambda: search(q["q"], q["month"], q["company"], clauses, method, vector=vectors[i]))
            place = next((n for n, (clause, _) in enumerate(found, 1) if clause["id"] in q["want"]), 99)
            return place, [clause["id"] for clause, _ in found], found[0][1] if found else 0
        # The reranker often hangs when it is asked several things at once.
        with ThreadPoolExecutor(2 if method == "reranked" else 5) as pool:
            results = list(pool.map(places, range(len(questions))))
        within = lambda n, chosen: f"{sum(results[i][0] <= n for i in chosen)}/{len(chosen)}"  # noqa: E731
        by_language = [within(5, [i for i in answerable if questions[i]["lang"] == lang]) for lang in ("en", "ur-latn", "ur")]
        print(f"{method:<10} {within(1, answerable):<6} {within(3, answerable):<6} {within(5, answerable):<7} "
              f"{by_language[0]:<8} {by_language[1]:<11} {by_language[2]}")
        if "--misses" in sys.argv and not final:
            for i in answerable:
                if results[i][0] > 3:
                    print(f"    {results[i][0] if results[i][0] < 99 else '-'} {questions[i]['q']} | want {questions[i]['want']} | got {results[i][1][:3]}")
            print("    best score, answerable:", sorted(round(results[i][2], 3) for i in answerable)[:8],
                  "| no answer:", sorted((round(r[2], 3) for i, r in enumerate(results) if i not in answerable), reverse=True))
    if asked:
        print(f"Postgres answered {len(answered)} of {len(asked)} searches.")


if __name__ == "__main__":
    main()
