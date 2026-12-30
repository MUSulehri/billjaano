# Bill Helpdesk

**Live demo:** https://billjaano.streamlit.app/

A helpdesk assistant for K-Electric, LESCO and IESCO electricity bills. It reads bill images, checks that the printed
figures agree, answers customers' questions and drafts replies for staff to edit.

## How to run
You need Python 3.10 or newer (built and tested with Python 3.10.5) and a Hugging Face token.

**1. Install.** Run these in the project folder:

    python -m venv .venv
    .venv\Scripts\activate          # Windows. On macOS or Linux: source .venv/bin/activate
    pip install -r requirements.txt
    copy .env.example .env          # macOS or Linux: cp .env.example .env

**2. Add your token.** Create one at https://huggingface.co/settings/tokens with permission to call Inference Providers,
then put it in `.env`. Usage is billed to that account. Never commit `.env`.

| Setting | Value |
|---|---|
| `HF_TOKEN` | Your Hugging Face token |
| `HF_MODEL` | `Qwen/Qwen3-VL-235B-A22B-Instruct` |
| `HF_PROVIDER` | `parasail` |

**3. Start the app.** It opens at http://localhost:8501.

    streamlit run app.py

**4. Use it.**
1. Upload one or more redacted bills (PNG or JPG). Each takes about half a minute to read.
2. Check the main figures. A yellow box says why if a bill needs review.
3. Ask questions in the chat, then draft a reply in English or Urdu.
4. Open "Generate level1.csv and level2.csv from the uploaded bills" to download the results. No templates are needed, but
   you can add your own to choose the bills, their order or the questions.

Uploaded bills and chats are lost when the page is refreshed.

### Generate both CSV files from a folder

    python run.py --bills "path/to/test/bills" --templates "path/to/test/csv" --output output

`--templates` is the folder with the empty `level1.csv` and `level2.csv`. Reading the ten test bills takes one to two
minutes. Finished readings are saved in `.readings`, so a second run takes seconds. Add `--fresh` to read every bill again.

### Run the tests
They need no token and make no model calls.

    python -m pytest -q

### Deploy (Streamlit Community Cloud)
Pushing to `main` updates the live app, which runs `app.py` on Python 3.12. Its secrets are `HF_TOKEN`, `HF_MODEL`
and `HF_PROVIDER`. The live app is open: anyone with the link can use the Hugging Face credit. To ask visitors for an
access code, add an `APP_PASSWORD` secret.

## AI usage
- **Models in the solution:** `Qwen/Qwen3-VL-235B-A22B-Instruct`, `BAAI/bge-m3` and `BAAI/bge-reranker-v2-m3`.
- **API and services:** Hugging Face Inference Providers, with Parasail for Qwen and HF Inference for the other two.
- **OCR libraries:** none.
- **Invoice or receipt extraction services:** none.
- **AI coding tools:** Claude Code (Claude Opus 5.6).

### Models used in the app
All models are called through **Hugging Face Inference Providers**, only from `llm.py`. No model runs on your computer.

| Model | Called through | Used for |
|---|---|---|
| `Qwen/Qwen3-VL-235B-A22B-Instruct` | Chat completion, provider Parasail | Reading bills, questions and replies |
| `BAAI/bge-m3` | Feature extraction, provider HF Inference | Background rules: search by meaning |
| `BAAI/bge-reranker-v2-m3` | Direct request, provider HF Inference | Background rules: put the best matches first |

### Why the Qwen model
- It accepts images, so it can read a bill photo directly, with its tables and Urdu text, and return JSON.
- The same model also handles text, so one model covers reading, questions and replies in English and Urdu.
- The provider is fixed because the same model reads bills differently at each provider. The temperature is 0, to keep
  results as steady as possible.

### When the Qwen model is called
| Step | What is sent | What it does | Calls |
|---|---|---|---|
| Read a bill | The image | Copies the printed text into JSON | 1, or 2 if the figures do not fit together |
| Click a common question | Nothing | Code works out the answer | 0 |
| Type a question | The question | Picks a matching common question, if there is one | 0 or 1 |
| Answer any other question | The question and facts from the bill | Writes a short answer | 1 or 2 |
| Draft a reply | The question and checked answer | Writes a polite message | 1 or 2 |
| Look up a background rule | The question and up to 3 rules | Explains the rules, with sources | 1 or 2 |

A call is also repeated if the service is busy. Generating the CSV files makes no further calls when the bills are already
read and the questions are the 12 common ones.

### What the model is not trusted with
- It does no arithmetic. Totals, averages and estimates are worked out in `answers.py`.
- An answer or draft with a number that is not in its facts is rejected, tried once more, then replaced by a safe message.
- It never decides whether a bill is correct. The checks are in `checks.py`.

### RAG: the background rules chat
Bills do not explain the rules behind them, such as what a fuel adjustment is or how to complain about a wrong bill. The
"Background rules" tab answers these questions for staff with RAG (retrieval-augmented generation): it first finds the
official rules that fit the question, then the model explains only those rules. No model was trained or fine-tuned.

**The knowledge base** is `rules/clauses.yaml`: 38 short clauses, each a plain summary with a link to its source, such as the
NEPRA Consumer Service Manual, tariff notifications and tax laws. A person compared each one with the official document, and
only clauses marked `checked: true` are used.

**How a question is answered** (`rules.py`):
1. **Filter.** Keep the clauses in force for the bill's company and month, so an old or wrong rule is not quoted.
2. **Search in two ways.** By shared words (BM25, written in `rules.py`) and by meaning (`BAAI/bge-m3`). Search by meaning
   also works when the question is in Urdu.
3. **Join the results.** The two rankings are combined with reciprocal rank fusion, and the best 10 are kept.
4. **Rerank.** `BAAI/bge-reranker-v2-m3` compares the question with each of the 10, and the best 3 are kept.
5. **Explain.** The Qwen model writes up to 3 short sentences and marks the rule behind each one.
6. **Check.** Code rejects the text if a sentence cites no rule, or has a number that is not in the rule it cites. After a second
   failure, staff see the rules without an explanation. The sources are always shown with links.

**Where the vectors are kept:** each clause has a saved vector of 1,024 numbers in `rules/vectors.npz`, so only the question is
sent to the embedding model. With 38 clauses, a file is enough and no vector database is needed.

**If a service is down:** without `bge-m3`, the search uses shared words only. Without the reranker, the joined order is used.

**Search score** on 30 questions held back from tuning, 27 of which have an answer in the clauses:

| Method | Right clause first | In the top 3 |
|---|---|---|
| Shared words (BM25) | 12 | 17 |
| Meaning (BGE-M3) | 21 | 27 |
| Both | 20 | 26 |
| Both, then reranked (used by the app) | 21 | 26 |

These were measured on 28 December 2026 in the earlier BillJaano version, with the same clauses, vectors and search method. The
set is small: search by meaning alone did about as well. It scores the search, not the wording of the explanations.

**Kept apart from the bill answers:** the RAG receives only the question, company and bill month. Answers, draft replies and
the CSV files never use it, and a test checks that. K-Electric is not covered, because none of its rules were collected.

### AI coding assistant
**Claude Code** (Anthropic), with the Claude Opus 5.6 model, was used as the coding assistant to write and test the code and
documentation. It is a development tool only: the app does not call Claude and needs no Anthropic key.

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
| `llm.py` | The only file that calls the Hugging Face models |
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
- **Outside rules are kept apart.** The guide says answers may use only the bill, so the RAG search is a separate, labelled
  tab for staff. See "RAG: the background rules chat" above.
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
