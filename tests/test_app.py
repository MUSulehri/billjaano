from pathlib import Path

from streamlit.testing.v1 import AppTest

import assistant
from bill import build
from tests.samples import SAMPLE, SUMMARY, changed
from tests.test_run import png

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


def fill(app, label, value):
    next(box for box in app.text_input if box.label == label).input(value)


def test_generate_says_which_folder_is_wrong(tmp_path):
    app = open_app()
    fill(app, "Folder of bill images", f'"{tmp_path}"')      # quoted, as Windows copies it
    fill(app, "Folder with the CSV templates", str(tmp_path / "nowhere"))
    next(b for b in app.button if b.label == "Generate").click().run()
    assert [e.value for e in app.error] == [f"Folder with the CSV templates: {tmp_path / 'nowhere'} does not exist."]


def test_generate_asks_for_empty_folders():
    app = open_app()
    next(b for b in app.button if b.label == "Generate").click().run()
    assert [e.value for e in app.error] == ["Folder of bill images: please enter a folder.",
                                            "Folder with the CSV templates: please enter a folder."]


def test_the_access_code_guards_the_whole_screen(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "right-code")
    app = open_app(build(SAMPLE))
    assert not app.button and not app.dataframe and "PKR" not in words(app)
    app.text_input[0].set_value("wrong").run()
    assert "not right" in app.error[0].value and not app.button
    app.text_input[0].set_value("right-code").run()
    assert app.button and app.dataframe and not app.exception
