import csv
import io
import json

import pytest
from PIL import Image

import reader
import run
from answers import INTENTS
from bill import build
from llm import ModelError
from tests.samples import SAMPLE, SUMMARY, changed


def png(width=800):
    buffer = io.BytesIO()
    Image.new("RGB", (width, 900), "white").save(buffer, "PNG")
    return buffer.getvalue()


def template_files(*ids):
    questions = [{"bill_id": i, "question_id": f"Q{n}", "question": text, "answer": ""}
                 for i in ids for n, (text, _) in enumerate(INTENTS.values(), 1)]
    return run.to_csv(run.LEVEL1, [{"bill_id": i, "json": ""} for i in ids]), run.to_csv(run.LEVEL2, questions)


@pytest.fixture
def folders(tmp_path):
    bills, templates = tmp_path / "bills", tmp_path / "csv"
    bills.mkdir(), templates.mkdir()
    ids = ["B_2", "A_1"]
    for bill_id in ids:
        (bills / f"{bill_id}.png").write_bytes(png())
    for file, data in zip(("level1.csv", "level2.csv"), template_files(*ids)):
        (templates / file).write_bytes(data)
    return bills, templates, tmp_path / "out"


def rows(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_both_files_keep_the_template_order_and_have_no_empty_cells(folders):
    bills, templates, output = folders
    run.generate(bills, templates, output, log=lambda text: None,
                 read=lambda data, bill_id: build(SAMPLE if bill_id == "A_1" else SUMMARY))
    first, second = rows(output / "level1.csv"), rows(output / "level2.csv")
    assert [r["bill_id"] for r in first] == ["B_2", "A_1"] and json.loads(first[1]["json"])["provider"] == "KE"
    before = rows(templates / "level2.csv")
    assert [{**r, "answer": ""} for r in second] == before and all(r["answer"] for r in second)


def test_nothing_is_written_if_a_bill_fails(folders):
    def fail(data, bill_id):
        raise ModelError("busy")
    with pytest.raises(RuntimeError, match="No files were written"):
        run.generate(*folders, log=lambda text: None, read=fail)
    assert not folders[2].exists()


def test_a_missing_image_is_named(folders):
    (folders[0] / "A_1.png").unlink()
    with pytest.raises(FileNotFoundError, match="A_1"):
        run.generate(*folders, log=lambda text: None, read=lambda *a: build(SAMPLE))


@pytest.mark.parametrize("data", [b"id,json\n", b"\xff\xfe\x00", b""])
def test_a_wrong_template_is_refused(data):
    with pytest.raises(ValueError, match="level1.csv"):
        run.read_rows(data, "level1.csv", run.LEVEL1)


def test_unusable_images_are_refused():
    with pytest.raises(reader.UnreadableBill, match="not an image"):
        reader.open_image(b"not a picture")
    with pytest.raises(reader.UnreadableBill, match="too small"):
        reader.open_image(png(300))


def test_personal_details_are_covered_before_the_image_is_used():
    assert reader.open_image(png(), "LESCO_0001").getpixel((650, 330)) != (255, 255, 255)
    assert reader.open_image(png(), "another").getpixel((650, 330)) == (255, 255, 255)


def test_a_doubtful_reading_is_read_again_and_the_better_one_kept(monkeypatch):
    replies = iter([json.dumps(changed(SAMPLE, total_charges="2,960.62")), "```json\n" + json.dumps(SAMPLE) + "\n```"])
    monkeypatch.setattr(reader, "chat", lambda *a, **k: next(replies))
    assert reader.read_bill(png()).total_charges == build(SAMPLE).total_charges


def test_a_good_reading_is_not_repeated(monkeypatch):
    replies = iter([json.dumps(SAMPLE)])
    monkeypatch.setattr(reader, "chat", lambda *a, **k: next(replies))
    assert reader.read_bill(png()).bill_month == "2026-04"


@pytest.mark.parametrize("reply", ["no json", "{}", '{"history": 5}'])
def test_a_picture_that_is_not_a_bill(monkeypatch, reply):
    monkeypatch.setattr(reader, "chat", lambda *a, **k: reply)
    with pytest.raises(reader.UnreadableBill):
        reader.read_bill(png())


def test_a_saved_reading_is_reused_until_the_image_changes(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(run, "SAVED", tmp_path)
    monkeypatch.setattr(run, "read_bill", lambda data, bill_id: calls.append(bill_id) or build(SAMPLE))
    first = run.saved_read(png(), "A_1")
    assert run.saved_read(png(), "A_1") == first and len(calls) == 1
    run.saved_read(png(810), "A_1")
    assert len(calls) == 2
