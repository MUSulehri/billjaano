from pathlib import Path

from streamlit.testing.v1 import AppTest

import assistant
from bill import build
from run import LEVEL2, read_rows
from tests.samples import SAMPLE, SUMMARY, changed
from tests.test_run import png, template_files

APP = str(Path(__file__).parent.parent / "app.py")


def open_app(*bills, error=None):
    app = AppTest.from_file(APP, default_timeout=30)
    app.session_state["cases"] = {
        str(i): {"file": f"bill_{i}.png", "data": png(), "bill": bill, "error": error, "chat": []}
        for i, bill in enumerate(bills)}
    app.session_state["uploads"] = 0
    return app.run()


def words(app):
    return " ".join(str(item.value) for kind in ("markdown", "subheader", "text", "error", "warning", "info", "caption")
                    for item in app.get(kind))


def test_the_empty_screen():
    app = open_app()
    assert not app.exception and "Upload bill photos" in words(app)


def test_cases_details_and_checks():
    app = open_app(build(SAMPLE), build(changed(SUMMARY, due_date=None)))
    assert not app.exception
    table = app.dataframe[0].value
    assert list(table["Status"]) == ["Needs review", "Ready"] and list(table["Provider"]) == ["IESCO", "KE"]
    assert "Units: Match" in words(app) and [m.value for m in app.metric][0] == "PKR 3,430"


def test_question_then_draft(monkeypatch):
    app = open_app(build(SAMPLE))
    app.text_input[0].input("If I don't pay on time, what late payment surcharges will be added?")
    app.button[0].click().run()
    assert not app.exception and "PKR 143.03" in words(app)
    monkeypatch.setattr(assistant, "chat", lambda *a, **k: "Dear customer, the first surcharge is PKR 143.03.")
    next(b for b in app.button if b.label == "Draft a reply").click().run()
    assert not app.exception and app.text_area[0].value.startswith("Dear customer")
    app.text_area[0].input("Edited").run()
    assert app.code[0].value == "Edited"


def test_a_failed_bill_shows_the_reason():
    app = open_app(None, error="This image is too small to read safely.")
    assert not app.exception and "too small" in words(app) and "Not read" in words(app)


def generate(app, *templates, own=True):
    if own:
        app.toggle[0].set_value(True).run()
    for box, data in zip([b for b in app.file_uploader if b.label.startswith("Empty")], templates):
        box.upload(box.label.split()[-1], data, "text/csv")
    next(b for b in app.button if b.label == "Generate").click()
    return app.run()


def test_generate_is_hidden_until_a_bill_is_read():
    for app in (open_app(), open_app(None, error="Too small")):
        assert not any(b.label == "Generate" for b in app.button)
    assert any(b.label == "Generate" for b in open_app(build(SAMPLE)).button)


def test_generate_offers_both_finished_files():
    app = generate(open_app(build(SAMPLE), build(SUMMARY)), *template_files("bill_1", "bill_0"))
    assert not app.exception and not app.error
    assert [b.label for b in app.get("download_button")] == ["Download level1.csv", "Download level2.csv"]
    assert b"bill_1" in app.session_state["finished"][1]["level1.csv"]


def test_generate_needs_no_templates():
    app = generate(open_app(build(SUMMARY), build(SAMPLE)), own=False)
    files = app.session_state["finished"][1]
    assert not app.exception and not app.error and len(app.get("download_button")) == 2
    ours = [{**row, "answer": ""} for row in read_rows(files["level2.csv"], "level2.csv", LEVEL2)]
    assert ours == read_rows(template_files("bill_0", "bill_1")[1], "level2.csv", LEVEL2)


def test_generate_says_which_bills_are_left_out_or_repeated():
    app = open_app(build(SAMPLE), build(SUMMARY), None, error="Too small")
    app.session_state["cases"]["1"]["file"] = "bill_0.jpg"
    app.run()
    assert [w.value.split(": ")[-1] for w in app.warning] == ["bill_0", "bill_2"]


def test_generate_names_a_bill_that_was_not_uploaded():
    app = generate(open_app(build(SAMPLE)), *template_files("bill_0", "bill_9"))
    assert "bill_9" in app.error[0].value and not app.get("download_button")


def test_generate_asks_for_both_templates():
    app = generate(open_app(build(SAMPLE)))
    assert [e.value for e in app.error] == ['Please add both templates, or turn off "Use my own templates".']


def test_the_access_code_guards_the_whole_screen(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "right-code")
    app = open_app(build(SAMPLE))
    assert not app.button and not app.dataframe and "PKR" not in words(app)
    app.text_input[0].set_value("wrong").run()
    assert "not right" in app.error[0].value and not app.button
    app.text_input[0].set_value("right-code").run()
    assert app.button and app.dataframe and not app.exception
