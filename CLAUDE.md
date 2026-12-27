# BillJaano

Prototype for a helpdesk: read a redacted Pakistani electricity bill, recalculate it in code,
draft an answer. Target: a working demo in two days, built from 26 December 2026. See README.md.

## Commands
    pip install -r requirements.txt
    python -m pytest -q
    python evals/run_eval.py
    python evals/run_search.py --misses     # scores the clause search
    python evals/run_replies.py --show      # real replies with their sources
    python load_db.py                       # copies the clauses into Postgres
    streamlit run app.py

## Rules
- The LLM never does arithmetic. All money is `Decimal` in `calculator.py`.
- Never invent a tariff rate. Values in `tariffs/` come from official notifications, with the source.
- Unsupported or unreconciled bills are referred to a person, not explained as fact. Questions about them can be
  answered, but doubtful figures are left out and every reply says the bill is not verified.
- Never commit or copy personal data from bills (name, address, CNIC, consumer ID, reference or
  meter numbers, barcodes). Do not open unredacted bills.
- Add or update a test with every calculator change. Tolerance is Rs 1.

## State
- Tests pass, including one real GEPCO bill (July 2025) with rates read off that bill.
  That bill blends 80% June and 20% July rates (pro-rata), so official July rates will not match it.
- `tariffs/2025-06.yaml` reconciles one real FESCO bill (unprotected, duty NA). Protected homes, duty percent
  and TV fee are null there, so those bills are referred. The surcharge SRO is still to be found.
- `tariffs/2025-07.yaml` has official slabs, FCA and QTA; surcharge, duty, GST and TV fee need sources.
- `tariffs/2026.yaml` covers March to December 2026. It reconciles one real MEPCO bill (May 2026) once its
  misread charges are corrected by hand. Income tax is calculated only if the bill charges it. Duty is Punjab only; the protected surcharge is null.
  December uses a new fuel charge on the current month's units, not yet checked against a real bill.
- See DEMO.md for the demo run-through.
- `app.py` is a chat screen. The bill check is the first reply; changing a field clears the earlier answers.
  Follow-ups are first rewritten as full questions (`standalone` in `explain.py`), then checked like any other.
- No reply is shown until `refused` in `explain.py` passes it: checks in code, then a separate model call (`review`).
  Anything but a clear PASS gets one retry, then the fallback. Jokes and unclear questions are asked back, not answered.
- Photo extraction read every amount on one real bill correctly. Reply drafting
  has been tried on one bill, in English and Roman Urdu.
- The model provider is fixed (`HF_PROVIDER`, default parasail): in testing DeepInfra lost history rows.
  Recheck real bills after any change to the prompt, model or provider.
- Not handled: K-Electric, solar, arrears, non-residential, lifeline, PDF input. Pro-rata
  bills are referred, but only if the bill is marked pro-rata or the agent sets `pro_rata`.

- Replies cite clauses from `rules/clauses.yaml`, found by `search.py` (keywords, BGE-M3 vectors, then a reranker).
  Only clauses with `checked: true` are used, and only a person sets that. Until all are checked, `tariffs/rules.md` is used too.
  The model marks rules as [R1]; code checks each mark and writes the source line. After editing a clause run
  `evals/run_search.py`, which also updates `rules/vectors.npz`, and commit both. Then run `load_db.py`.
- `db.py` compares vectors in Neon (Postgres with pgvector, `DATABASE_URL`). If it fails or is out of date, `search.py` uses
  `rules/vectors.npz`. The file alone says which clauses are checked. Only public rules go in the database.
- GitHub runs the tests on every push. `tests/test_db.py` needs `TEST_DATABASE_URL` for its Postgres test: never point it at
  the real database, since it replaces the rows.
- `evals/questions.yaml` holds back 30 questions. `run_search.py --final` was run once, on 28 December 2026 (scores in README.md).
  Do not tune on them or run them again; a new final score needs new questions.
- The live app must use the read-only login: `APP_DATABASE_URL` in `.env` goes in Streamlit's secrets as `DATABASE_URL`.

## Next
1. Find the surcharge SRO, the protected surcharge rate and the duty percentages, so more bills reconcile.
2. Read the due date from the bill.
3. Add redacted bills as eval cases.
