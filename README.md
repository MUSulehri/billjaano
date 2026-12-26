# BillJaano (prototype)

Reads a redacted electricity bill, recalculates it in code and drafts a reply for a helpdesk agent.
Scope: residential (A-1) bills from government DISCOs. Everything else is referred to a person.

## Run

    python -m venv .venv
    source .venv/bin/activate      # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python -m pytest -q
    export HF_TOKEN=...            # PowerShell: $env:HF_TOKEN="..."
    export HF_MODEL=...            # a vision-language chat model served by HF Inference Providers
    streamlit run app.py

## Before it can calculate a real bill

1. Fill every `null` in `tariffs/2026.yaml` from official notifications, and add each billing month
   under `adjustments`.
2. Check the calculation assumptions against those notifications and a real bill:
   - protected homes are priced block by block; unprotected homes pay one rate on all units
   - whether the fixed charge is per connection or per kW (the July 2025 test bill charges a flat Rs 200)
   - which charges duty and GST apply to
   - which month's units the fuel adjustment uses (`fca_units`)
3. Replace the TODO lines in `tariffs/rules.md`.

Bills may carry charges this version does not model. They appear as an unverified difference and
the bill is referred.

## Limits

- Photos only (JPG or PNG). Screenshot a PDF bill first.
- The figure check stops new numbers in a reply, but not a correct number used wrongly. An agent
  must read every draft.
- Redact names, addresses, reference and meter numbers and QR codes before uploading.
