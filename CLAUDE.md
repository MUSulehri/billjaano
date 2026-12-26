# BillJaano

Prototype for a helpdesk: read a redacted Pakistani electricity bill, recalculate it in code,
draft an answer. Target: a working demo in two days, built from 26 December 2026. See README.md.

## Commands
    pip install -r requirements.txt
    python -m pytest -q
    python evals/run_eval.py
    streamlit run app.py

## Rules
- The LLM never does arithmetic. All money is `Decimal` in `calculator.py`.
- Never invent a tariff rate. Values in `tariffs/` come from official notifications, with the source.
- Unsupported or unreconciled bills are referred to a person, not explained as fact.
- Never commit or copy personal data from bills (name, address, CNIC, consumer ID, reference or
  meter numbers, barcodes). Do not open unredacted bills.
- Add or update a test with every calculator change. Tolerance is Rs 1.

## State
- Tests pass, including one real GEPCO bill (July 2025) with rates read off that bill.
- `tariffs/2026.yaml` is still all nulls; `tariffs/rules.md` is all TODO.
- Photo extraction and reply drafting have not been run against a real model.
- Not handled: K-Electric, solar, arrears, non-residential, lifeline, pro-rata readings
  (a pro-rata bill is not yet detected or referred), PDF input.

## Next
1. Refer pro-rata bills to a person (needs a field in `schema.py`).
2. Make the app pick the tariff file by billing month.
3. Fill official rates, then add redacted bills as eval cases.
4. Try extraction with a real vision model.
