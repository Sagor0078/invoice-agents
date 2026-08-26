# Invoice Intake Automation

Reads Sample Trading Co.'s supplier invoices (PDF/JPG, some scanned/handwritten),
extracts structured data with Gemini vision, verifies it before trusting it, and
registers it into the provided mock accounting API — flagging anything it isn't
confident about for a human to review instead of guessing.

## Setup

Requires Python 3.9+. 

1. Create a `.env` file in the repo root with your Gemini API key:
   ```
   GEMINI_API_KEY=your-key-here
   ```
2. Run everything with one command:
   ```bash
   ./run.sh
   ```
   This creates a virtualenv, installs dependencies, starts the mock accounting
   API (`accounting_api.py`) on `http://localhost:8080`, and runs extraction +
   verification + registration across every invoice in `invoices/`.

Useful flags:
```bash
./run.sh --reset      # wipe previously registered invoices first (fresh run)
./run.sh --no-cache   # ignore the local extraction cache, re-call the LLM for every invoice
```

### Or with `make`

```bash
make run       # same as ./run.sh — creates the venv, installs deps, starts
               # the mock accounting API, and processes all 12 invoices
make reset     # same, but clears previously registered invoices first
```

`make help` lists every target, including `api` (the HTTP API below), `accounting`
(the mock accounting API alone), `stop`, and `clean`.

## Output

- Console: a per-invoice line (`registered` / `duplicate` / `needs_review` / `failed`, with reason) and a summary count.
- `output/summary.json`: full machine-readable results for every invoice.
- `output/review_queue.html`: a static report of anything flagged for human review — source image next to the extracted fields and the reason it wasn't auto-registered. Open it directly in a browser.
- `curl -H 'X-API-Key: demo-key-1234' http://localhost:8080/invoices` to see what actually landed in the accounting system.

The mock API keeps running after `./run.sh` exits (PID in `.api.pid`) so you can
inspect `/invoices` afterwards. Stop it with `kill $(cat .api.pid)`.

## Re-running / idempotency

Running `./run.sh` again is safe:
- Extraction results are cached on disk by file content hash (`.cache/`), so a
  re-run doesn't re-spend LLM calls on invoices it has already read.
- Registration is de-duplicated by the accounting API itself
  (`partner_code` + `invoice_number`) — a second attempt at an already-registered
  invoice comes back as `DUPLICATE_INVOICE`, which the pipeline reports as
  `duplicate`, not as an error, and does not re-submit.

## HTTP API (upload one invoice, get extraction + verification back)

For interactive/single-invoice use instead of the batch `./run.sh` flow:

```bash
source .venv/bin/activate   # after ./run.sh has set it up at least once
uvicorn api:app --port 8090
```

Then upload a file:
```bash
curl -X POST http://localhost:8090/extract -F "file=@invoices/invoice_04.jpg"
```

Returns the extracted fields plus verification results (recomputed subtotal/tax/total,
supplier match against `GET /partners`, and `would_auto_register` with the specific
`review_reasons` if not). This endpoint only extracts and verifies — it does not call
`POST /invoices`, so nothing gets registered. Interactive docs at `http://localhost:8090/docs`.

`POST /extract` against `invoice_01.pdf` from the Swagger UI at `/docs`:

![Swagger UI showing a POST /extract request against invoice_01.pdf and its 200 response: extracted invoice_number YM-2026-0107, issue_date 2026-01-07, due_date 2026-02-28, supplier_name_printed 株式会社山田製作所, supplier_registration_no T1010001000101, and line items with description, quantity, unit, unit_price, amount, tax_rate_percent, and tax_code.](docs/ouput.png)

## Review screen (human-in-the-loop)

Open `http://localhost:8090/review` (same `uvicorn api:app` process as above) to see
every invoice `./run.sh` flagged as `needs_review` or `failed` — source image next to
the extracted fields, editable, with **Register** and **Reject** actions:

- **Register** — lets you correct the supplier, dates, or totals (line items are shown
  read-only), then calls the real `POST /invoices` with your corrected values. Success
  removes it from the queue; a rejection from the accounting API shows its exact error
  and leaves it in the queue to fix again.
- **Reject** — marks it as reviewed-and-declined without registering anything.

This is the accept/edit/reject loop described in `SUBMISSION.md` §3/§8 — it reads and
writes `output/summary.json` (the same file `./run.sh` produces) and the `.cache/`
extractions, so it reflects whatever the last batch run actually flagged.

## Project layout

```
accounting_api.py     mock accounting system (verbatim from the assignment spec)
main.py                batch pipeline entry point / orchestration (extract + verify + register)
api.py                 FastAPI upload endpoint (extract + verify one invoice, no registration)
pipeline/
  config.py             env vars, thresholds
  document_loader.py     PDF text-layer extraction / rasterization, JPG loading
  gemini_extract.py      vision LLM call, extraction prompt + JSON schema
  normalize.py            date normalization, tax-code mapping, arithmetic recompute
  partner_match.py        fuzzy-match printed supplier name/registration no. against GET /partners
  accounting_client.py    thin HTTP client for the accounting API
  cache.py                extraction cache (by file hash)
  report.py               review-queue HTML generator
invoices/               the 12 sample invoices
```

## System design

This is the *production-scale* design this prototype is built toward (queue, worker pool,
reconciliation job) — not a diagram of `main.py`'s current sequential loop. See
`SUBMISSION.md` §4 for the design reasoning behind the prototype as it stands today.

![System design: documents arrive by email or upload into an intake queue; an extraction worker pool (LLM-bound) loads and routes each document, calls the LLM, then verifies the result with no further LLM calls; a decision gate either passes the invoice to the Accounting API Adapter or sends it straight to the Review Queue; the adapter's outcomes (201 registered, 409 duplicate, 4xx/422 rejected) fan out to registration, a no-op, or the Review Queue; a human reviewer edits fields and registers directly through the Accounting API Adapter, skipping re-extraction, or rejects it; separately, a Document Store retains source files and a nightly Reconciliation Job diffs the accounting system's records against them, feeding any mismatch back into the Review Queue.](docs/system-design.png)
