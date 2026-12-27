import hmac
import json
import os
import time
from pathlib import Path

import streamlit as st

from calculator import TariffNotConfigured, calculate, check_history, fill_protected, month_name, tariff_for
from escalate import compare, gap_reasons, input_reasons, result_reasons
from explain import explain
from extract import TOO_SMALL, extract_bill, is_small
from schema import Bill

TARIFFS = Path(__file__).parent / "tariffs"
BLANK = Bill().model_dump_json(indent=2)
EXAMPLES = ("Why is this bill so high?", "Mera bill itna zyada kyun aya hai?", "How can I pay less next month?")
# The customer's messages sit on the right in a bubble, and replies are plain text.
STYLE = """<style>
[data-testid="stChatMessage"] {background: transparent; padding: 0.25rem 0;}
[data-testid="stChatMessage"] > [data-testid^="stChatMessageAvatar"] {display: none;}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
  background: #F0EEE6; border-radius: 1.1rem; padding: 0.7rem 1rem;
  width: fit-content; max-width: 80%; margin-left: auto;}
</style>"""
# "New bill" also opens the chat box's file picker. Browsers allow that only during the click itself, so it is done
# in the page. The script may be loaded again, but must listen only once.
PICKER = """<script>
if (!window.billPicker) {
  window.billPicker = true;
  document.addEventListener("click", (event) => {
    if (event.target.closest(".st-key-new_bill button")) {
      document.querySelector('[data-testid="stChatInput"] input[type="file"]')?.click();
    }
  });
}
</script>"""

st.set_page_config(page_title="BillJaano", page_icon=":material/bolt:")
st.html(STYLE)
state = st.session_state


def check_access():
    """On a public link, ask for the code in APP_PASSWORD, so strangers cannot use the model. Off when it is not set."""
    code = os.environ.get("APP_PASSWORD")
    if not code or state.get("allowed"):
        return
    st.title("BillJaano")
    typed = st.text_input("Access code", type="password")
    if typed:
        if hmac.compare_digest(typed.encode(), code.encode()):
            state.allowed = True
            st.rerun()
        time.sleep(1)   # slows down guessing
        st.error("That code is not right.")
    st.stop()


def new_bill():
    state.update(fields=BLANK, chat=[], about=BLANK, photo=None, problem=None, asked=None)


def ask(question):
    state.asked = question


check_access()
st.html(PICKER, unsafe_allow_javascript=True)
if "chat" not in state:
    typed = state.get("fields", BLANK)
    new_bill()
    state.fields = state.about = typed

sent = st.chat_input("Ask about the bill, or attach a photo of a new one", accept_file=True,
                     file_type=["jpg", "jpeg", "png"], submit_mode="disable")
if sent:
    state.asked = (sent if isinstance(sent, str) else sent.text).strip() or None
    if not isinstance(sent, str) and sent.files:
        # A new photo starts again, so nothing from the last customer is left on screen.
        photo, question = sent.files[0], state.asked
        new_bill()
        state.photo, state.asked = photo.getvalue(), question
        with st.chat_message("user"):
            st.image(state.photo, width=220)
            if question:
                st.write(question)
        if is_small(state.photo):
            state.problem = TOO_SMALL
        else:
            with st.chat_message("assistant"), st.spinner("Reading the bill. It might take some time."):
                try:
                    state.fields = state.about = extract_bill(state.photo, photo.type).model_dump_json(indent=2)
                except Exception as error:
                    state.problem = f"Could not read the bill: {error}"
        st.rerun()

with st.sidebar:
    st.title("BillJaano")
    st.button("New bill", key="new_bill", icon=":material/add:", on_click=new_bill, width="stretch")
    st.caption("Prototype. Upload only redacted bills: the image is sent to a hosted model.")
    # Folded away until there is a bill to check.
    with st.expander("Check the fields", expanded=state.fields != BLANK):
        text = st.text_area("Correct anything that is wrong, or type the bill in, then press Ctrl+Enter",
                            key="fields", height=460)

if text != state.about:
    # Earlier answers used the old figures.
    if state.chat:
        st.toast("The fields changed, so earlier answers were cleared.")
    state.about, state.chat, state.problem = text, [], None

if state.photo:
    with st.chat_message("user"):
        st.image(state.photo, width=220)
if state.problem:
    with st.chat_message("assistant"):
        st.error(state.problem)

try:
    bill = Bill.model_validate(json.loads(text))
except ValueError as error:
    st.error(f"Invalid fields: {error}")
    st.stop()

if bill == Bill():
    if not state.photo:
        st.title("Which bill can I help with?")
        st.write("Attach a photo of an electricity bill below. I check each charge against the official rates, "
                 "then help you answer the customer's questions.")
    if state.asked:
        state.asked = None
        st.info("Attach a bill photo first, or type the bill in under \"Check the fields\".")
    st.stop()

bill, judged = fill_protected(bill, TARIFFS)
bill, doubtful = check_history(bill)
reasons = input_reasons(bill, judged)
# If the only problem is that the charges do not add up, still calculate, to show which figures look wrong.
misread = bool(reasons) and reasons == gap_reasons(bill)
result = None
if misread or not reasons:
    try:
        result = calculate(bill, tariff_for(bill.billing_month, TARIFFS))
        reasons = reasons or result_reasons(bill, result)
    except (TariffNotConfigured, ValueError) as error:
        reasons.append(str(error))
# A referred bill can still be discussed once it has been read, but every reply says it is not verified.
can_ask = not reasons or bool(bill.billing_month and bill.units is not None)


def show_bill():
    month_ok = bool(bill.billing_month) and 1 <= int(bill.billing_month[5:7]) <= 12
    facts = [bill.company, month_name(bill.billing_month) if month_ok else None,
             None if bill.units is None else f"{bill.units} units",
             None if bill.total_payable is None else f"Rs {bill.total_payable:,} to pay"]
    st.markdown("**" + " · ".join(fact for fact in facts if fact) + "**")
    if reasons:
        st.warning("Refer to a person:\n\n" + "\n".join(f"- {r}" for r in reasons))
    else:
        st.success("The bill reconciles with the tariff file.")
    if judged and bill.protected is not None:
        st.write(f"{'Protected' if bill.protected else 'Not protected'}. {judged}")
    if doubtful:
        st.info("Check these months in the history against the photo: " + ", ".join(map(month_name, doubtful))
                + ". The bill is too large for the units, so a digit may be missing. They are left out of the "
                  "comparisons until corrected.")
    if result:
        with st.expander("Printed and calculated charges", expanded=misread):
            rows = compare(bill, result)
            payable = bill.total_payable - bill.arrears
            rows.append({"charge": "total", "printed": payable, "calculated": result["total"],
                         "difference": payable - result["total"]})
            st.table([{k: "blank" if v is None else str(v) for k, v in row.items()} for row in rows])
            if misread:
                st.info("Check the rows with a large difference against the photo. Type what the photo shows, not "
                        "the calculated amount. Also check units, fca_units and sanctioned_load_kw, which the "
                        "calculation uses.")
            for note in ("slab_note", "fixed_note", "fca_note", "change_note", "history_note"):
                if result[note]:
                    st.write(result[note])
    if reasons and can_ask:
        st.caption("You can still ask about this bill. Replies leave out doubtful figures and say that the bill "
                   "needs checking.")


with st.chat_message("assistant"):
    show_bill()

for question, reply in state.chat:
    st.chat_message("user").write(question)
    st.chat_message("assistant").write(reply)

question, state.asked = state.asked, None
if question:
    st.chat_message("user").write(question)
    with st.chat_message("assistant"):
        if not can_ask:
            st.info("Fill in the billing month and units under \"Check the fields\" first.")
        else:
            try:
                with st.spinner("Writing and checking the reply"):
                    reply = explain(question, bill, result, reasons=reasons, earlier=state.chat)
                st.write(reply)
                state.chat = [*state.chat, (question, reply)]
            except Exception as error:
                st.error(f"Could not draft a reply: {error}")
elif can_ask and not state.chat:
    with st.container(horizontal=True):
        for example in EXAMPLES:
            st.button(example, on_click=ask, args=(example,))
