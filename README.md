# Bill Helpdesk

**Live demo:** https://billjaano.streamlit.app/

A helpdesk assistant for K-Electric, LESCO and IESCO electricity bills. It reads bill images, checks that the printed
figures agree, answers customers' questions and drafts replies for staff to edit.

## Set up
Python 3.10 or newer (built and tested with Python 3.10.5). Run these in the project folder:

    python -m venv .venv
    .venv\Scripts\activate          # Windows. On macOS or Linux: source .venv/bin/activate
    pip install -r requirements.txt
    copy .env.example .env          # macOS or Linux: cp .env.example .env

Then put a Hugging Face token in `.env`. It needs permission to call Inference Providers, and usage is billed to it.

## Start the app

    streamlit run app.py

## Deploy (Streamlit Community Cloud)
Pushing to `main` updates the live app, which runs `app.py` on Python 3.12. Its secrets are `HF_TOKEN`, `HF_MODEL`
and `HF_PROVIDER`. The live app is open: anyone with the link can use the Hugging Face credit. To ask visitors for an
access code, add an `APP_PASSWORD` secret.

## Generate both CSV files

    python run.py --bills "path/to/test/bills" --templates "path/to/test/csv" --output output

`--templates` is the folder with the empty `level1.csv` and `level2.csv`. Reading the ten test bills takes one to two
minutes. Finished readings are saved in `.readings`, so a second run takes seconds. Add `--fresh` to read every bill again. In the
app, upload the bills, then open "Generate level1.csv and level2.csv from the uploaded bills" and
download the finished files. It needs no templates, but you can add your own to choose the bills, order or questions.

## Run the tests
They use no API key and make no model calls.

    python -m pytest -q

## AI usage
- **Model in the solution:** `Qwen/Qwen3-VL-235B-A22B-Instruct`, for reading images, routing questions, free-form answers
  and draft replies.
- **Models for the background rules panel only:** `BAAI/bge-m3` (search by meaning) and `BAAI/bge-reranker-v2-m3` (ranking),
  plus the Qwen model above for the short explanation.
- **API and service:** Hugging Face Inference Providers, with Parasail for the Qwen model and HF Inference for the other two.
- **OCR libraries and invoice extraction services:** none.
- **AI tools used to write the code:** Claude Code (Claude Opus 5.6).

## How it works
| File | Job |
|---|---|
| `reader.py` | Sends the image to the model, which copies the printed text into JSON |
| `bill.py` | Turns that text into typed values: signs, dates, months, line types |
| `checks.py` | The four bill checks and the case status |
| `answers.py` | Works out the answers to the 12 common questions |
| `assistant.py` | Routes a question, answers other questions, drafts replies |
| `rules.py` | Finds and explains official rules for staff (RAG), kept apart from the answers |
| `run.py` | Generates the CSV files |
| `app.py` | The helpdesk screen |

## Design decisions
- **The model copies, code interprets.** The model returns text as printed. Code decides that `38209CR` is negative, that
  "Additional Surcharge (PHL)" is a surcharge and so on, so these rules can be tested.
- **No arithmetic by the model.** Every average, difference and estimate comes from `answers.py`. The 12 common questions
  are answered fully in code, so the CSV answers do not vary in wording or figures.
- **Other questions** go to the model with facts prepared in code. An answer or draft with a number that is not in those
  facts is rejected, tried once more, then replaced by a safe message.
- **A doubtful reading is repeated once.** If printed figures do not fit together, the bill is read again and the reading with fewer
  problems is kept whole. Values are never changed to make a check pass.
- **Privacy.** Names, addresses and ID numbers are not requested or stored. `masks.yaml` covers personal details that
  the supplied redaction missed before an image is shown or sent to the model.
- **Outside rules are kept apart.** The guide says answers may use only the bill, so the RAG search is a separate,
  labelled "Background rules" tab for staff. It receives only the question, provider and bill month. The CSV files, answers and
  draft replies never use it, and a test checks that. It searches 38 short clauses, each compared by a person with the
  official document, by shared words and by meaning. Code rejects an explanation if a sentence has no source or has a number that
  is not in the rule it cites.
- **Nothing half-finished.** If any bill cannot be read, no CSV file is written.

## Choices where the guide leaves room
- **Peak and off-peak meters:** no single reading is printed, so `previous_reading` and `current_reading` are null.
- **Total FPA on LESCO and IESCO bills** is printed outside the charges section, so it is not in `charges`. Cost estimates
  add it.
- **"Total Electricity Charges"** on summary bills is recorded as `energy`, and "Net Electricity Charges" is `total_charges`.
- **"Last 12 months"** means the 12 months before the bill. If counting the bill's own month changes the answer to the
  highest month, both are given.

## Known limitations
- On `IESCO_0002` a paper fold hides part of a digit in the tax amount. The model reads 3516, but the other printed
  figures suggest 8516. The value is left as read and the case is marked "Needs review".
- A misread value that breaks no check can go unnoticed, such as one month's units in the history.
- The check on free-form answers covers numbers, not wording. Staff should read each reply before sending it.
- Next month's units and all costs are rough estimates from the bill's own figures. They do not use tariff rates.
- Background rules cover LESCO and IESCO only; no K-Electric rules were collected. They are summaries, so staff should open
  the linked source.
- `masks.yaml` covers only the supplied bills. Other bills should be redacted before upload.
