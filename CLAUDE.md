# Bill Helpdesk

A helpdesk assistant for K-Electric, LESCO and IESCO bills: reads bill images, checks that the printed figures agree,
answers questions and drafts replies. See README.md for the file list, design decisions and limitations.
It replaced BillJaano, an earlier app that recalculated bills from tariffs; that code is in git history at `1bc49db`.

## Commands
    pip install -r requirements.txt
    python -m pytest -q          # no API key, no model calls
    streamlit run app.py
    python run.py --bills path/to/bills --templates path/to/csv --output output

## Rules
- The model copies printed text and never does arithmetic. Figures come from `answers.py`.
- Never change a value to make a check pass. Doubtful bills are marked "Needs review".
- `rules.py` is background for staff only. Answers, drafts and the CSV files must never use it (a test checks this).
- Never commit or copy personal data from bills (name, address, CNIC, consumer ID, reference or meter numbers,
  barcodes), bill images, `.readings/` or `output/`. Do not open unredacted bills.
- Add or update a test with every change to `bill.py`, `checks.py` or `answers.py`.
- Only a person sets `checked: true` on a clause in `rules/clauses.yaml`. An edited clause also needs a new vector in
  `rules/vectors.npz`; the script that made them is `evals/run_search.py` at `1bc49db`.
- The provider is fixed (`HF_PROVIDER`, default parasail). Recheck real bills after changing the prompt, model or provider.
- Pushing to `main` updates the live app. It is open on purpose, so anyone can use the Hugging Face credit;
  setting `APP_PASSWORD` in its secrets turns the access code back on.
