"""Helpdesk screen: upload bills, review each case, ask questions and draft a reply.

It uses the same read_bill() and answer() as run.py, so the screen and the CSV files always agree.
"""
import hashlib
import hmac
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import streamlit as st

from answers import INTENTS, day, money, name, num
from assistant import answer, draft_reply
from bill import Bill
from checks import MATCH, MISMATCH, READY, REVIEW, review_reasons, run_checks, status
from llm import ModelError
from reader import UnreadableBill, open_image, read_bill
from rules import NOT_COLLECTED, background, link
from run import LEVEL1, LEVEL2, WORKERS, blank_templates, fill_templates, read_rows

ALL = "All"
FAILED = "Not read"
CHAT_HEIGHT = 480
RULE_QUESTIONS = {
    "Fuel adjustment": "What is a fuel adjustment?",
    "Late payment": "What is the late payment surcharge?",
    "GST": "What is GST charged on?",
    "Fixed charge": "What is the fixed charge?",
    "Instalments": "Can a customer pay a bill in instalments?",
    "Wrong bill": "How does a customer complain about a wrong bill?",
    "Disconnection": "When can supply be disconnected for not paying?",
    "Faulty meter": "How is a customer billed while the meter is faulty?"}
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
    title = f"Reading {len(new)} bill{'s' if len(new) > 1 else ''}. Each takes about half a minute."
    with st.status(title, expanded=True), ThreadPoolExecutor(WORKERS) as pool:
        bar = st.progress(0.0, f"0 of {len(new)} done")
        jobs = {pool.submit(read_case, *item): case_id for case_id, item in new.items()}
        cases = {}
        for done, job in enumerate(as_completed(jobs), 1):
            case = cases[jobs[job]] = job.result()
            bar.progress(done / len(new), f"{done} of {len(new)} done")
            st.text(f"\u2713 {case['file']}" if case["bill"] else f"\u2717 {case['file']}: could not be read")
    state.cases.update((case_id, cases[case_id]) for case_id in new)     # in the order they were uploaded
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


def show_summary(bill: Bill) -> None:
    """The main figures, and why the bill needs review if it does."""
    for column, (title, value) in zip(st.columns(4), (
            ("Payable by due date", shown(bill.payable_within_due_date, money)),
            ("Due date", shown(bill.due_date, day)),
            ("Payable after due date", shown(bill.payable_after_due_date, money)),
            ("Units consumed", shown(bill.units_consumed, num)))):
        column.metric(title, value)
    reasons = review_reasons(bill)
    if reasons:
        st.warning("**Compare this bill with the picture before replying.**\n\n" + "\n".join(f"- {r}" for r in reasons),
                   icon=":material/warning:")


def show_details(bill: Bill) -> None:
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
        "Payable after due date": shown(bill.payable_after_due_date, money),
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
    st.caption("Differences of up to PKR 1 count as a match. The checks never change the values read from the bill.")


def suggestions(key: str, questions: dict[str, str]) -> str | None:
    """A button for each question. Returns the full question that was clicked."""
    clicked = None
    with st.container(horizontal=True, gap="small"):
        for title, text in questions.items():
            if st.button(title, key=f"{key}_{title}", help=text):
                clicked = text
    return clicked


def show_chat(key: str, items: list[dict], questions: dict[str, str], heading: str, hint: str, placeholder: str,
              reply, show_reply) -> None:
    """A chat that scrolls in its own panel, so the page stays the same length however many questions are asked.

    reply(question) makes the item to keep, and show_reply(key, item) shows it.
    """
    clicked = None
    panel = st.container(height=CHAT_HEIGHT, autoscroll=True, key=f"chat_{key}")
    with panel:
        for index, item in enumerate(items):
            with st.chat_message("user", avatar=":material/person:"):
                st.text(item["question"])
            with st.chat_message("assistant", avatar=":material/bolt:"):
                show_reply(f"{key}_{index}", item)
        if not items:
            st.markdown(f"**{heading}**")
            st.caption(hint)
            clicked = suggestions(key, questions)
    if items:
        with st.popover("Common questions", key=f"more_{key}_{len(items)}"):    # a new key closes it after a click
            clicked = suggestions(key, questions)
    typed = st.chat_input(placeholder, key=f"ask_{key}")
    question = clicked or (typed or "").strip()
    if not question:
        return
    with panel:
        with st.chat_message("user", avatar=":material/person:"):
            st.text(question)
        with st.chat_message("assistant", avatar=":material/bolt:"):
            try:
                with st.spinner("Working on it"):
                    items.append(reply(question))
            except ModelError as error:
                st.error(str(error))
                return
    st.rerun()


def show_answer(key: str, item: dict) -> None:
    st.text(item["answer"])     # plain text, so symbols in an answer are never read as formatting
    with st.container(horizontal=True, vertical_alignment="center"):
        drafting = st.button("Draft a reply", key=f"draft_{key}")
        language = st.segmented_control("Reply language", ["English", "Urdu"], default="English", key=f"lang_{key}",
                                        label_visibility="collapsed")
    if drafting:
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


def show_questions(case_id: str, case: dict) -> None:
    show_chat(case_id, case["chat"], {label(kind): text for kind, (text, _) in INTENTS.items()},
              "What does the customer want to know?",
              "Choose a common question or type one below. Each question is answered on its own, from this bill only.",
              "Type the customer's question",
              lambda question: {"question": question, "answer": answer(case["bill"], question), "draft": None}, show_answer)


def show_found(key: str, item: dict) -> None:
    """The explanation, with the official rules it came from."""
    found = item["found"]
    st.text(found.message)
    if found.explained:
        st.caption("Written by AI from the rules below. Check the source before relying on it.")
    if not found.clauses:
        return
    with st.expander(f"Official rules ({len(found.clauses)})", expanded=not found.explained):
        for number, clause in enumerate(found.clauses, 1):
            st.markdown(f"**[{number}] {clause['topic']}**")
            st.text(clause["text"])
            page = f", page {clause['page']}" if clause.get("page") else ""
            st.link_button(f"{clause['document']['title']}{page}", link(clause), icon=":material/open_in_new:")


def show_rules(case_id: str, case: dict) -> None:
    st.info("For staff only. These official rules are not printed on the bill. They are never used in the answers, "
            "draft replies or CSV files.")
    bill = case["bill"]
    if bill.provider == "KE":
        st.text(NOT_COLLECTED)
        return
    show_chat(f"rules_{case_id}", case.setdefault("lookups", []), RULE_QUESTIONS, "What do you want to look up?",
              "Choose a topic or type a question below. Each question is looked up on its own.",
              "Type a question about the rules",
              lambda question: {"question": question, "found": background(question, bill.provider, bill.bill_month)},
              show_found)


def show_case(case_id: str) -> None:
    case = state.cases[case_id]
    current = case_status(case)
    colour = {READY: "green", REVIEW: "orange"}.get(current, "red")
    st.subheader(f"{case['file']}  :{colour}-badge[{current}]")
    if case["bill"]:
        show_summary(case["bill"])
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


def show_welcome() -> None:
    steps = (("1. Upload", "Add one or more bill photos above. Each takes about half a minute to read."),
             ("2. Review", "See the amount, due date and units, and whether the printed figures agree."),
             ("3. Reply or download", "Answer the customer's question, draft a reply, or download the results as CSV files."))
    for column, (title, text) in zip(st.columns(3), steps):
        with column.container(border=True):
            st.markdown(f"**{title}**")
            st.write(text)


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
st.markdown("Read an electricity bill, check its figures and answer the customer's questions.")
st.info("**Upload redacted bills only.** Cover names, addresses, and ID, reference and meter numbers first. "
        "Images are sent to an outside AI model.", icon=":material/lock:")
files = st.file_uploader("Upload one or more bills (K-Electric, LESCO or IESCO)", type=["png", "jpg", "jpeg"],
                         accept_multiple_files=True, key=f"files_{state.uploads}")
if files:
    add_cases(files)
    state.uploads += 1      # empties the upload box, ready for the next bills
    st.rerun()
if state.cases:
    show_cases()
    show_generate()
    st.divider()
    show_case(state.selected if state.get("selected") in state.cases else next(iter(state.cases)))
else:
    show_welcome()
