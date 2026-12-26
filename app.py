import hashlib
import json
from pathlib import Path

import streamlit as st

from calculator import TariffNotConfigured, calculate, check_history, fill_protected, month_name, tariff_for
from escalate import compare, gap_reasons, input_reasons, result_reasons
from explain import explain
from extract import TOO_SMALL, extract_bill, is_small
from schema import Bill

TARIFFS = Path(__file__).parent / "tariffs"

st.title("BillJaano")
st.caption("Prototype. Upload only redacted bills: the image is sent to a hosted model.")

upload = st.file_uploader("Bill photo", type=["jpg", "jpeg", "png"])
if upload:
    image = upload.getvalue()
    digest = hashlib.sha256(image).hexdigest()
    # A new file clears the previous customer's fields.
    if st.session_state.get("digest") != digest:
        st.session_state.digest = digest
        st.session_state.fields = Bill().model_dump_json(indent=2)
    small = is_small(image)
    if small:
        st.error(TOO_SMALL)
    if st.button("Read bill", disabled=small):
        try:
            st.session_state.fields = extract_bill(image, upload.type).model_dump_json(indent=2)
        except Exception as error:
            st.error(f"Could not read the bill: {error}")
else:
    if st.session_state.get("digest") or "fields" not in st.session_state:
        st.session_state.digest = None
        st.session_state.fields = Bill().model_dump_json(indent=2)

st.subheader("Check the fields")
text = st.text_area("Correct anything that is wrong, or type the bill in", key="fields", height=420)

try:
    bill = Bill.model_validate(json.loads(text))
except ValueError as error:
    st.error(f"Invalid fields: {error}")
    st.stop()

bill, judged = fill_protected(bill, TARIFFS)
if judged and bill.protected is not None:
    st.info(f"{'Protected' if bill.protected else 'Not protected'}. {judged}")

bill, doubtful = check_history(bill)
if doubtful:
    st.info("Check these months in the history against the photo: " + ", ".join(map(month_name, doubtful))
            + ". The bill is too large for the units, so a digit may be missing. They are left out of the "
              "comparisons until corrected.")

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

if result:
    st.subheader("Printed and calculated charges")
    rows = compare(bill, result)
    payable = bill.total_payable - bill.arrears
    rows.append({"charge": "total", "printed": payable, "calculated": result["total"],
                 "difference": payable - result["total"]})
    st.table([{k: "-" if v is None else str(v) for k, v in row.items()} for row in rows])
    if misread:
        st.info("Check the rows with a large difference against the photo. Type what the photo shows, not the "
                "calculated amount. Also check units, fca_units and sanctioned_load_kw, which the calculation uses.")
    st.write(result["slab_note"])
    st.write(result["fixed_note"])
    st.write(result["fca_note"])
    if result["change_note"]:
        st.write(result["change_note"])
    if result["history_note"]:
        st.write(result["history_note"])

if reasons:
    st.warning("Refer to a person:\n\n" + "\n".join(f"- {r}" for r in reasons))
else:
    st.success("The bill reconciles with the tariff file.")

# A referred bill can still be discussed once it has been read, but every reply says it is not verified.
if not reasons or (bill.billing_month and bill.units is not None):
    if reasons:
        st.caption("You can still ask about this bill. Replies leave out doubtful figures and say that the bill "
                   "needs checking.")
    question = st.text_input("Customer's question")
    if question and st.button("Draft reply"):
        try:
            st.write(explain(question, bill, result, reasons=reasons))
        except Exception as error:
            st.error(f"Could not draft a reply: {error}")
