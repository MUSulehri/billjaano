# BillJaano (prototype)

**Live demo:** https://billjaano.streamlit.app/ (access code on request)

Reads a redacted electricity bill, recalculates it in code and drafts a reply for a helpdesk agent.
Scope: residential (A-1) bills from government DISCOs. Everything else is referred to a person.

## Run

    python -m venv .venv
    source .venv/bin/activate      # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python -m pytest -q
    cp .env.example .env           # then put your Hugging Face token in .env; never commit it
    streamlit run app.py

## Sources in replies

Replies about rules cite the official document and page. Each rule is a short clause in `rules/clauses.yaml` that
a person has compared with the document. A question is matched to clauses by shared words and by meaning
(BGE-M3 vectors in Postgres with pgvector), then a reranker picks the best five. The model marks the rules it used,
and code writes the source line, so it cannot invent a document or page.

To use Postgres, put `DATABASE_URL` in `.env` and run `python load_db.py`, again after each edited clause.
Without a database, or when it is down, the vectors saved in `rules/vectors.npz` are used and results are the same.

Search score on 30 questions held back from tuning, 27 of which have an answer in the clauses (28 December 2026):

| Method | Right clause first | In the top 3 | In the top 5 |
|---|---|---|---|
| Shared words (BM25) | 12 | 17 | 19 |
| Meaning (BGE-M3) | 21 | 27 | 27 |
| Both | 20 | 26 | 27 |
| Both, then reranked (used by the app) | 21 | 26 | 27 |

The set is small, and 11 of the 27 are in Urdu script. This scores the search, not the wording of the replies.

## Deploy (Streamlit Community Cloud)

1. Sign in at share.streamlit.io with GitHub, choose **Create app**, and pick this repository, branch `main`
   and `app.py`.
2. Under **Advanced settings**, choose Python 3.12 and paste these secrets with your own values:

       HF_TOKEN = "..."
       HF_MODEL = "Qwen/Qwen3-VL-235B-A22B-Instruct"
       HF_PROVIDER = "parasail"
       APP_PASSWORD = "a long access code"
       DATABASE_URL = "postgresql://..."      # optional; use a login that can only read the clauses table

   Without `APP_PASSWORD`, anyone with the link can use your Hugging Face credit.
3. Pushing to `main` updates the live app.

## Before it can calculate a real bill

1. Rates are loaded for June 2025 and March to December 2026. Fill any `null` in `tariffs/` from official
   notifications, and add each new billing month under `adjustments`. When rates change, add another file with its own `effective_from` and
   `effective_to`: the app picks the file that covers the billing month.
2. Check the calculation assumptions against those notifications and a real bill:
   - protected homes are priced block by block; unprotected homes pay one rate on all units
   - whether the fixed charge is per connection or per kW (per kW from February 2026)
   - which charges duty and GST apply to
   - which month's units the fuel adjustment uses (`fca_units`)

Bills may carry charges this version does not model. They appear as an unverified difference and
the bill is referred.

## Limits

- Photos only (JPG or PNG). Screenshot a PDF bill first.
- Every reply is checked twice before it is shown: code stops figures that are not on the bill or in the rules,
  then a second AI call looks for wrong reasons and unanswered questions. That call can miss mistakes, so an
  agent must still read every draft.
- Redact names, addresses, reference and meter numbers and QR codes before uploading.
