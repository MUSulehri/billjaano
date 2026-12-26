"""Score the pipeline on your own bills. Run from the project folder: python evals/run_eval.py

For each bill add evals/cases/<name>.json:
    {"bill": {hand-typed fields}, "should_refer": false, "image": "<name>.jpg"}
"image" is optional; with it, field extraction is scored too (needs HF_TOKEN and HF_MODEL).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from calculator import TariffNotConfigured, calculate, fill_protected, tariff_for  # noqa: E402
from escalate import input_reasons, result_reasons  # noqa: E402
from extract import extract_bill  # noqa: E402
from schema import Bill  # noqa: E402


def reasons_for(bill):
    bill, judged = fill_protected(bill, ROOT / "tariffs")
    reasons = input_reasons(bill, judged)
    if reasons:
        return reasons
    try:
        return result_reasons(bill, calculate(bill, tariff_for(bill.billing_month, ROOT / "tariffs")))
    except (TariffNotConfigured, ValueError) as error:
        return [str(error)]


def flatten(data):
    printed = data.pop("printed")
    return {**data, **{f"printed.{k}": v for k, v in printed.items()}}


def main():
    cases = sorted((ROOT / "evals" / "cases").glob("*.json"))
    if not cases:
        sys.exit("No cases yet. See the instructions at the top of this file.")
    correct = fields_ok = fields_all = 0
    for path in cases:
        case = json.loads(path.read_text(encoding="utf-8"))
        truth = Bill.model_validate(case["bill"])
        reasons = reasons_for(truth)
        ok = bool(reasons) == case["should_refer"]
        correct += ok
        print(f"{path.stem}: {'PASS' if ok else 'FAIL'} {reasons}")
        if case.get("image"):
            image = path.parent / case["image"]
            mime = "image/png" if image.suffix.lower() == ".png" else "image/jpeg"
            expected = flatten(truth.model_dump())
            expected.pop("protected")  # judged in code, not read from the photo
            try:
                found = flatten(extract_bill(image.read_bytes(), mime).model_dump())
            except Exception as error:
                print(f"  extraction failed: {error}")
                found = {}
            wrong = [k for k, v in expected.items() if k not in found or found[k] != v]
            fields_ok += len(expected) - len(wrong)
            fields_all += len(expected)
            print(f"  wrong fields: {wrong}")
    print(f"\nRefer or answer decisions correct: {correct}/{len(cases)}")
    if fields_all:
        print(f"Fields extracted correctly: {fields_ok}/{fields_all}")


if __name__ == "__main__":
    main()
