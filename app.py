"""Helpdesk screen: upload bills, review each case, ask questions and draft a reply.

It uses the same read_bill() and answer() as run.py, so the screen and the CSV files always agree.
"""
import hashlib
import hmac
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import streamlit as st

from answers import INTENTS, day, money, name, num
from assistant import answer, draft_reply
from bill import Bill
from checks import MATCH, MISMATCH, READY, REVIEW, run_checks, status
from llm import ModelError
from reader import UnreadableBill, open_image, read_bill
from rules import background, link
from run import LEVEL1, LEVEL2, WORKERS, blank_templates, fill_templates, read_rows

ALL = "All"
FAILED = "Not read"
ICONS = {MATCH: ":green[:material/check_circle:]", MISMATCH: ":red[:material/error:]"}
TYPES = {"fpa": "Fuel adjustment", "gst": "GST"}

st.set_page_config(page_title="Bill Helpdesk", page_icon=":material/bolt:", layout="wide")
state = st.session_state
state.setdefault("cases", {})       # case id -> {"file", "data", "bill", "error", "chat"}
state.setdefault("uploads", 0)


def shown(value, form=str) -> str:
    return "Not available" if value is None else form(value)


def label(kind: str) -> str:
    return TYPES.get(kind, kind.replace("_", " ").capitalize())


def case_status(case: dict) -> str:
    return status(case["bill"]) if case["bill"] else FAILED


def read_case(file: str, data: bytes) -> dict:
    case = {"file": file, "data": data, "bill": None, "error": None, "chat": []}
    try:
        case["bill"] = read_bill(data, Path(file).stem)
    except (UnreadableBill, ModelError) as error:
        case["error"] = str(error)
    except Exception:   # one bad file must not stop the others
        case["error"] = "Something went wrong while reading this bill. Please try again."
    return case


def add_cases(files) -> None:
    new = {}
    for file in files:
        data = file.getvalue()
        case_id = hashlib.sha256(data).hexdigest()[:12]
        if case_id not in state.cases:
            new[case_id] = (file.name, data)
    if not new:
        return
    with st.spinner(f"Reading {len(new)} bill{'s' if len(new) > 1 else ''}. Each takes about half a minute."):
        with ThreadPoolExecutor(WORKERS) as pool:
            state.cases.update(zip(new, pool.map(lambda item: read_case(*item), new.values())))
    state.selected = next(iter(new))


def case_row(case: dict) -> dict:
    bill = case["bill"] or Bill()
    return {"Status": case_status(case), "File": case["file"], "Provider": bill.provider or "-",
            "Bill month": name(bill.bill_month) if bill.bill_month else "-",
            "Payable (PKR)": None if bill.payable_within_due_date is None else float(bill.payable_within_due_date),
            "Due date": bill.due_date}


def show_cases() -> None:
    st.subheader("Cases")
    first, second, third = st.columns(3)
    wanted = first.selectbox("Status", [ALL, READY, REVIEW, FAILED])
    provider = second.selectbox("Provider", [ALL, "KE", "LESCO", "IESCO"])
    order = third.selectbox("Sort by", ["Newest upload", "Due date", "Amount payable"])
    rows = [(case_id, case_row(case)) for case_id, case in reversed(state.cases.items())]
    rows = [(case_id, row) for case_id, row in rows
            if wanted in (ALL, row["Status"]) and provider in (ALL, row["Provider"])]
    if order == "Due date":
        rows.sort(key=lambda item: (item[1]["Due date"] is None, str(item[1]["Due date"])))
    elif order == "Amount payable":
        rows.sort(key=lambda item: -(item[1]["Payable (PKR)"] or 0))
    if not rows:
        st.info("No case matches these filters.")
        return
    picked = st.dataframe([row for _, row in rows], hide_index=True, on_select="rerun", selection_mode="single-row",
                          key=f"cases_{wanted}_{provider}_{order}_{len(rows)}",
                          column_config={"Payable (PKR)": st.column_config.NumberColumn(format="localized"),
                                         "Due date": st.column_config.DateColumn(format="D MMM YYYY")})
    if picked.selection.rows:
        state.selected = rows[picked.selection.rows[0]][0]
    st.caption("Click the box beside a case to open it.")


def show_details(bill: Bill) -> None:
    for column, (title, value) in zip(st.columns(3), (
            ("Payable by due date", shown(bill.payable_within_due_date, money)),
            ("Payable after due date", shown(bill.payable_after_due_date, money)),
            ("Units consumed", shown(bill.units_consumed, num)))):
        column.metric(title, value)
    left, right = st.columns(2)
    left.table({"Bill": {
        "Provider": shown(bill.provider), "Tariff": shown(bill.tariff),
        "Sanctioned load": shown(bill.sanctioned_load_kw, lambda v: f"{v} kW"),
        "Bill month": shown(bill.bill_month, name), "Reading date": shown(bill.reading_date, day),
        "Issue date": shown(bill.issue_date, day), "Due date": shown(bill.due_date, day)}})
    right.table({"Amounts": {
        "Previous reading": shown(bill.previous_reading, lambda v: f"{v:,}"),
        "Current reading": shown(bill.current_reading, lambda v: f"{v:,}"),
        "Total charges": shown(bill.total_charges, money), "Total taxes": shown(bill.total_taxes, money),
        "Current bill": shown(bill.current_bill, money), "Arrears": shown(bill.arrears, money),
        "Total FPA (separate line)": shown(bill.total_fpa, money)}})
    for title, lines, empty in (("Charges", bill.charges, "No charge lines are printed."),
                                ("Taxes", bill.taxes, "The bill prints only a combined tax amount.")):
        st.markdown(f"**{title}**")
        if lines:
            st.table([{"Line on the bill": line.label, "Type": label(line.type), "Amount": money(line.amount)}
                      for line in lines])
        else:
            st.caption(empty)
    if bill.history:
        st.markdown("**Units by month**")
        units = [{"Month": row.month, "Units": float(row.units)} for row in bill.history if row.units is not None]
        if bill.units_consumed is not None and bill.bill_month:
            units.append({"Month": bill.bill_month, "Units": float(bill.units_consumed)})
        st.bar_chart(units, x="Month", y="Units", height=220)
    with st.expander("Level 1 JSON"):
        st.json(bill.level1())


def show_checks(bill: Bill) -> None:
    for check in run_checks(bill):
        icon = ICONS.get(check.result, ":gray[:material/help:]")
        st.markdown(f"{icon} **{check.name}: {check.result}**  \n{check.detail}")
    missing = [text for text, value in (("due date", bill.due_date),
                                        ("amount payable by the due date", bill.payable_within_due_date)) if value is None]
    if missing:
        st.warning(f"The {' and '.join(missing)} could not be read, so this case needs review.")
    st.caption("Differences of up to PKR 1 count as a match. The checks never change the values read from the bill.")


def show_questions(case_id: str, case: dict) -> None:
    with st.form(f"ask_{case_id}", clear_on_submit=True):
        typed = st.text_input("Customer's question", placeholder="Such as: What happens if I pay late?")
        common = st.selectbox("Or choose a common question", [text for text, _ in INTENTS.values()], index=None)
        asked = st.form_submit_button("Get answer", type="primary")
    question = typed.strip() or common
    if asked and not question:
        st.info("Type a question or choose one first.")
    elif asked:
        try:
            with st.spinner("Working out the answer"):
                case["chat"].insert(0, {"question": question, "answer": answer(case["bill"], question), "draft": None})
        except ModelError as error:
            st.error(str(error))
    for index, item in enumerate(case["chat"]):
        key = f"{case_id}_{len(case['chat']) - index}"
        with st.container(border=True):
            st.markdown(f"**{item['question']}**")
            st.text(item["answer"])     # plain text, so symbols in an answer are never read as formatting
            language = st.segmented_control("Reply language", ["English", "Urdu"], default="English", key=f"lang_{key}")
            if st.button("Draft a reply", key=f"draft_{key}"):
                try:
                    with st.spinner("Writing the reply"):
                        item["draft"] = draft_reply(item["question"], item["answer"], language or "English")
                        state[f"text_{key}"] = item["draft"]
                except ModelError as error:
                    st.error(str(error))
            if item["draft"]:
                item["draft"] = st.text_area("Reply (edit before sending)", item["draft"], height=200, key=f"text_{key}")
                st.caption("Copy the final text with the button at its top right.")
                st.code(item["draft"], language=None, wrap_lines=True)


def show_rules(case_id: str, case: dict) -> None:
    st.info("For staff only. These official rules are not printed on the bill. They are never used in the answers, "
            "draft replies or CSV files.")
    bill = case["bill"]
    with st.form(f"rules_{case_id}"):
        question = st.text_input("What do you want to look up?", placeholder="Such as: What is a fuel adjustment?")
        asked = st.form_submit_button("Find rules")
    if asked and question.strip():
        try:
            with st.spinner("Searching the rules"):
                case["rules"] = (question.strip(), background(question.strip(), bill.provider, bill.bill_month))
        except ModelError as error:
            st.error(str(error))
    elif asked:
        st.info("Type a question first.")
    if not case.get("rules"):
        return
    question, found = case["rules"]
    st.markdown(f"**{question}**")
    st.text(found.message)
    if found.explained:
        st.caption("Written by AI from the rules below. Check the source before relying on it.")
    for number, clause in enumerate(found.clauses, 1):
        with st.container(border=True):
            st.markdown(f"**[{number}] {clause['topic']}**")
            st.text(clause["text"])
            page = f", page {clause['page']}" if clause.get("page") else ""
            st.link_button(f"{clause['document']['title']}{page}", link(clause), icon=":material/open_in_new:")


def show_case(case_id: str) -> None:
    case = state.cases[case_id]
    current = case_status(case)
    colour = {READY: "green", REVIEW: "orange"}.get(current, "red")
    st.subheader(f"{case['file']}  :{colour}-badge[{current}]")
    picture, work = st.columns([2, 3], gap="large")
    with picture:
        try:
            st.image(open_image(case["data"], Path(case["file"]).stem), width="stretch")
        except UnreadableBill:
            st.info("There is no image to show.")
    with work:
        if case["error"]:
            st.error(case["error"])
            if st.button("Try again"):
                with st.spinner("Reading the bill again"):
                    state.cases[case_id] = read_case(case["file"], case["data"])
                st.rerun()
            return
        ask, details, checks, outside = st.tabs(["Questions and reply", "Extracted details", "Bill check", "Background rules"])
        with ask:
            show_questions(case_id, case)
        with details:
            show_details(case["bill"])
        with checks:
            show_checks(case["bill"])
        with outside:
            show_rules(case_id, case)


def show_generate() -> None:
    bills = {Path(case["file"]).stem: case["bill"] for case in state.cases.values() if case["bill"]}
    if not bills:
        return
    with st.expander("Generate level1.csv and level2.csv from the uploaded bills"):
        st.caption(f"Makes both files for the {len(bills)} bill{'s' if len(bills) > 1 else ''} read so far, "
                   "with the 12 common questions answered for each.")
        names = [Path(case["file"]).stem for case in state.cases.values() if case["bill"]]
        repeated = sorted({text for text in names if names.count(text) > 1})
        unread = sorted({Path(case["file"]).stem for case in state.cases.values()} - set(bills))
        if repeated:
            st.warning(f"More than one bill has this file name, so only the newest is used: {', '.join(repeated)}")
        if unread:
            st.warning(f"Not included, because they could not be read: {', '.join(unread)}")
        first = second = None
        own = st.toggle("Use my own templates (optional)")
        if own:
            st.caption("Use this to choose the bills, their order or the questions. Each bill_id must be the file name of "
                       "an uploaded bill without its ending, such as KESC_0002 for KESC_0002.png.")
            left, right = st.columns(2)
            first = left.file_uploader("Empty level1.csv", type="csv")
            second = right.file_uploader("Empty level2.csv", type="csv")
        # Finished files are offered only while the templates and bills they came from are unchanged
        source = (own, first and first.getvalue(), second and second.getvalue(),
                  [case_id for case_id, case in state.cases.items() if case["bill"]])
        if st.button("Generate"):
            state.pop("finished", None)
            if own and not (first and second):
                st.error("Please add both templates, or turn off \"Use my own templates\".")
                return
            try:
                with st.spinner("Filling in both files"):
                    if own:
                        rows = (read_rows(first.getvalue(), "level1.csv", LEVEL1),
                                read_rows(second.getvalue(), "level2.csv", LEVEL2))
                    else:
                        rows = blank_templates(sorted(bills))
                    files = fill_templates(*rows, bills)
                state.finished = (source, files)
            except (ValueError, RuntimeError, ModelError) as error:
                st.error(str(error))
        if state.get("finished") and state.finished[0] == source:
            st.success("Both files are ready.")
            for column, (file, data) in zip(st.columns(2), state.finished[1].items()):
                column.download_button(f"Download {file}", data, file, "text/csv")


def check_access() -> None:
    """On a public link, ask for the code in APP_PASSWORD, so strangers cannot use the model. Off when it is not set."""
    code = os.environ.get("APP_PASSWORD")
    if not code or state.get("allowed"):
        return
    typed = st.text_input("Access code", type="password")
    if typed:
        if hmac.compare_digest(typed.encode(), code.encode()):
            state.allowed = True
            st.rerun()
        time.sleep(1)   # slows down guessing
        st.error("That code is not right.")
    st.stop()


st.title("Bill Helpdesk")
check_access()
files = st.file_uploader("Upload one or more bills (K-Electric, LESCO or IESCO)", type=["png", "jpg", "jpeg"],
                         accept_multiple_files=True, key=f"files_{state.uploads}",
                         help="Upload redacted bills only. Images are sent to a hosted AI model.")
if files:
    add_cases(files)
    state.uploads += 1      # empties the upload box, ready for the next bills
    st.rerun()
if state.cases:
    show_cases()
    st.divider()
    show_case(state.selected if state.get("selected") in state.cases else next(iter(state.cases)))
    st.divider()
else:
    st.info("Upload bill photos to start. Each one becomes a case with its details, a bill check and answers.")
show_generate()
