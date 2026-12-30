"""Read a folder of bills and write level1.csv and level2.csv from the supplied templates.

    python run.py --bills path/to/bills --templates path/to/csv --output output
"""
import argparse
import csv
import hashlib
import io
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from dotenv import load_dotenv

from answers import INTENTS
from assistant import answer
from bill import Bill
from checks import run_checks, status
from llm import ENV_FILE, ModelError
from reader import UnreadableBill, read_bill

IMAGES = (".png", ".jpg", ".jpeg")
LEVEL1 = ["bill_id", "json"]
LEVEL2 = ["bill_id", "question_id", "question", "answer"]
WORKERS = 8     # bills read at the same time; more makes the model service refuse requests


SOURCE = Path(__file__).parent
SAVED = SOURCE / ".readings"    # finished readings, so a second run need not read the same bills again


def saved_read(data: bytes, bill_id: str) -> Bill:
    """Reuse a reading if the image, the model and the code that reads bills are all unchanged."""
    load_dotenv(ENV_FILE)
    key = hashlib.sha256(data + f"{bill_id}|{os.environ.get('HF_MODEL')}|{os.environ.get('HF_PROVIDER')}".encode())
    for file in ("reader.py", "bill.py", "checks.py", "masks.yaml"):
        key.update((SOURCE / file).read_bytes())
    path = SAVED / f"{key.hexdigest()[:24]}.json"
    if path.exists():
        return Bill.model_validate_json(path.read_text(encoding="utf-8"))
    bill = read_bill(data, bill_id)
    SAVED.mkdir(exist_ok=True)
    path.write_text(bill.model_dump_json(indent=1), encoding="utf-8")
    return bill


def read_rows(data: bytes, file: str, columns: list[str]) -> list[dict]:
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), restval="")
        if reader.fieldnames != columns:
            raise ValueError(f"{file} should have the columns {', '.join(columns)}")
        return list(reader)
    except (UnicodeDecodeError, csv.Error):
        raise ValueError(f"{file} is not a CSV file saved as UTF-8") from None


def to_csv(columns: list[str], rows: list[dict]) -> bytes:
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, columns)
    writer.writeheader()
    writer.writerows(rows)
    return text.getvalue().encode("utf-8")


def blank_templates(bill_ids: list[str]) -> tuple[list[dict], list[dict]]:
    """The rows of both templates for these bills, with the 12 common questions for each."""
    level2 = [{"bill_id": bill_id, "question_id": f"Q{number}", "question": question, "answer": ""}
              for bill_id in bill_ids for number, (question, _) in enumerate(INTENTS.values(), 1)]
    return [{"bill_id": bill_id, "json": ""} for bill_id in bill_ids], level2


def fill_templates(level1: list[dict], level2: list[dict], bills: dict[str, Bill]) -> dict[str, bytes]:
    """Both finished files, by name. Raises an error unless every bill is there and every cell gets a value."""
    missing = [bill_id for bill_id in dict.fromkeys(row["bill_id"] for row in level1 + level2) if bill_id not in bills]
    if missing:
        raise ValueError(f"These bills in the templates have not been read: {', '.join(missing)}")
    first = [{**row, "json": json.dumps(bills[row["bill_id"]].level1(), ensure_ascii=False)} for row in level1]
    with ThreadPoolExecutor(WORKERS) as pool:
        answers = list(pool.map(lambda row: answer(bills[row["bill_id"]], row["question"]), level2))
    if any(not text.strip() for text in answers):
        raise RuntimeError("An answer is empty. No files were written.")
    second = [{**row, "answer": text} for row, text in zip(level2, answers)]
    return {"level1.csv": to_csv(LEVEL1, first), "level2.csv": to_csv(LEVEL2, second)}


def generate(bills: Path, templates: Path, output: Path, log: Callable[[str], None] = print,
             read: Callable[..., Bill] = saved_read) -> dict[str, Bill]:
    """Fill both templates. Nothing is written unless every bill was read and every cell has a value."""
    level1 = read_rows((templates / "level1.csv").read_bytes(), "level1.csv", LEVEL1)
    level2 = read_rows((templates / "level2.csv").read_bytes(), "level2.csv", LEVEL2)
    images = {path.stem: path for path in sorted(bills.iterdir()) if path.suffix.lower() in IMAGES}
    missing = [row["bill_id"] for row in level1 if row["bill_id"] not in images]
    if missing:
        raise FileNotFoundError(f"No image in {bills} for: {', '.join(missing)}")

    def one(bill_id: str) -> tuple[str, Optional[Bill], str]:
        try:
            bill = read(images[bill_id].read_bytes(), bill_id)
        except (UnreadableBill, ModelError) as error:
            return bill_id, None, str(error)
        results = ", ".join(f"{check.name}: {check.result}" for check in run_checks(bill))
        return bill_id, bill, f"{status(bill)} ({results})"

    read_bills, failed = {}, []
    with ThreadPoolExecutor(WORKERS) as pool:
        for bill_id, bill, message in pool.map(one, [row["bill_id"] for row in level1]):
            log(f"{bill_id}: {message}")
            if bill is None:
                failed.append(bill_id)
            else:
                read_bills[bill_id] = bill
    if failed:
        raise RuntimeError(f"Could not read {', '.join(failed)}. No files were written. Please run it again.")

    files = fill_templates(level1, level2, read_bills)
    output.mkdir(parents=True, exist_ok=True)
    for file, data in files.items():
        (output / file).write_bytes(data)
    log(f"Wrote {len(level1)} rows to level1.csv and {len(level2)} rows to level2.csv in {output}")
    return read_bills


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate level1.csv and level2.csv from a folder of bills.")
    parser.add_argument("--bills", type=Path, required=True, help="folder of .png and .jpg bills")
    parser.add_argument("--templates", type=Path, required=True, help="folder with the empty level1.csv and level2.csv")
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "output")
    parser.add_argument("--fresh", action="store_true", help="read every bill again, ignoring saved readings")
    args = parser.parse_args()
    try:
        generate(args.bills, args.templates, args.output, read=read_bill if args.fresh else saved_read)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
