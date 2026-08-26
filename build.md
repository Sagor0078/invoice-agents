# Build Prompt: AI Invoice Intake Automation (Take-Home Assignment)

> Paste this whole document into Claude Code (or another agentic coding assistant) as the
> initial instruction. It is written so the assistant can work mostly autonomously, but it
> flags the two places where it should stop and ask you (the candidate) for a decision.

---

## 0. Context you must internalize before writing code

You are completing a take-home assignment for an "AI Agent Engineer" role. The deliverable
is graded on **judgment and communication as much as code**. Score breakdown:

- Requirements & scoping — 30 pts
- Design & technology choices — 20 pts
- Implementation (runs, AI-output verification, integration) — 30 pts
- Production considerations (cost, limits, risk) — 10 pts
- Communication (SUBMISSION.md, demo) — 10 pts

**Do not over-engineer.** The brief explicitly says an 8-hour effort will not finish
everything, and rewards a submission that explains what it cut over one that burns 30 hours
finishing every optional item. Build the required core solidly, do 1-2 optional items well,
and spend real time on `SUBMISSION.md` — it "carries the most weight."

The client (a Japanese SME, Sample Trading Co.) wants their accounting staff to stop
hand-typing supplier invoices (PDF, scanned image, some handwritten) into an existing
accounting system that already has an API. The real pain points, read between the lines:

- Manual entry is slow and creates month-end overtime.
- A typo nearly caused a **duplicate payment** — correctness/duplicate-prevention matters
  more than raw speed.
- They want to **keep their existing accounting system** (don't propose replacing it).
- Layouts vary by supplier and some documents are scanned/handwritten — extraction accuracy
  will vary, so a human-in-the-loop story is expected, not full autonomy.

---

## 1. Environment setup (do this first, verify before building anything else)

1. Create `accounting_api.py` at the repo root from the source block in section 8 of
   `TAKE_HOME.md` (copy verbatim — **do not modify its behavior**, it's graded against as-is).
2. Confirm it runs with vanilla Python 3.9+, no pip installs:
   ```bash
   python3 accounting_api.py
   curl http://localhost:8080/health
   ```
3. Fetch and inspect `GET /partners` and `GET /tax-codes` to see the exact supplier master
   (5 partners, Japanese names + aliases + tax registration numbers) and tax codes
   (`T10` = 10%, `T08` = 8%, floor-rounded per tax code on that code's subtotal).
4. Read every error code in the spec (`UNAUTHORIZED`, `PARTNER_NOT_FOUND`,
   `UNKNOWN_TAX_CODE`, `DUE_DATE_BEFORE_ISSUE_DATE`, `DUPLICATE_INVOICE`,
   `AMOUNT_MISMATCH`, `VALIDATION_ERROR`) — your pipeline must handle each one
   gracefully, not just the happy path.
5. Inspect all 12 sample invoices in `invoices/` (3 text-layer PDFs, 8 scanned JPGs,
   1 scanned-image-only PDF) before designing extraction, to gauge real layout variety.

**STOP AND ASK ME:** which LLM/OCR provider and API key I want to use (e.g., Claude API
with vision, GPT-4o, Gemini, a local Ollama vision model, or a dedicated OCR service like
Google Document AI / Azure Document Intelligence). Don't assume — this is called out
explicitly in the brief as a decision to document with reasoning in Section 4 of
SUBMISSION.md. Default suggestion if I don't have a preference: a multimodal LLM with
vision input (handles PDFs converted to images and JPGs uniformly, understands Japanese
natively, and needs no separate OCR step) — but confirm before wiring in a key.

---

## 2. What to build — required scope

### 2.1 Extraction pipeline
- Normalize input: text-layer PDFs → extract text directly (e.g., `pdfplumber`/`pypdf`);
  scanned PDFs and JPGs → rasterize to image and send to a vision-capable LLM.
- Single extraction prompt/schema (JSON mode / structured output) that pulls: invoice
  number, issue date, due date, supplier name as printed, tax registration number if
  present, line items (description, quantity, unit, unit price, amount, tax rate/code),
  subtotal, tax amount, total amount. Use the Japanese field-label glossary from
  `TAKE_HOME.md` §1 as guidance in the prompt (請求書番号, 発行日, お支払期日, 品名・摘要,
  数量, 単位, 単価, 金額, 小計, 消費税, 税率, 合計/御請求金額, 登録番号).
- Normalize extracted dates to `YYYY-MM-DD`, amounts to integers (JPY has no decimals),
  and tax rates to the API's `T10`/`T08` codes.
- **Supplier matching**: match the extracted/printed supplier name (and tax registration
  number, if present — it's a stronger key than the name) against `GET /partners`,
  including the `aliases` list. Fuzzy-match Japanese strings since OCR/handwriting will
  introduce variants. If no confident match, flag for human review rather than guessing.

### 2.2 Verification layer (required — the brief explicitly asks "how did you verify
what the AI produced")
Implement at least one concrete, explainable check, e.g.:
- Recompute subtotal/tax/total from line items yourself (same arithmetic the API uses:
  tax = floor(subtotal-per-tax-code × rate), summed) and compare to what the LLM extracted
  *before* calling the API — catches extraction/arithmetic errors early rather than relying
  solely on the API's `AMOUNT_MISMATCH` response.
- Confidence score or self-consistency check (e.g., re-extract or ask the model to flag
  fields it's unsure of) for scanned/handwritten documents specifically.
- Be ready to explain in SUBMISSION.md *why* you picked this check over others.

### 2.3 Registration into the accounting API
- Map normalized data to the exact POST `/invoices` schema.
- Handle every error code distinctly: retry-safe on `DUPLICATE_INVOICE` (skip, don't
  re-submit), surface `PARTNER_NOT_FOUND`/`UNKNOWN_TAX_CODE`/`AMOUNT_MISMATCH` to a review
  queue rather than crashing the batch, and stop-and-report on `UNAUTHORIZED`.
- Idempotency: running the pipeline twice on the same invoice set must not double-register
  (this directly addresses the CEO's "almost paid twice" complaint — make this explicit in
  your submission).

### 2.4 One-command startup
- A single script (`./run.sh`, `make run`, or `npm run start` / `python main.py`) that:
  starts the mock accounting API, runs extraction + verification + registration across all
  12 sample invoices, and prints/logs a per-invoice result summary (registered / needs
  review / failed, with reason).
- Document this exact command in your own `README.md`.

---

## 3. Optional scope — pick 1, at most 2, and say why in SUBMISSION.md §3

Suggested priority order (highest leverage for the effort, given the CEO's stated pain
points):
1. **Human review screen** for low-confidence or failed extractions — even a minimal
   CLI/HTML table showing extracted fields next to the source image with an
   accept/edit/reject action. This is the most defensible line between "automation" and
   "human review," which the brief calls out as something they specifically evaluate.
2. **Low-confidence handling** — routing rule (e.g., below X% confidence, or any
   handwritten-looking field, always goes to review instead of auto-registering).
3. **Production cost/limits estimate** — required content-wise anyway for SUBMISSION.md §7,
   but if time allows, back it with real token/API-call counts measured from this run
   rather than estimates.

Do not attempt all three if it threatens the 8-hour target — pick based on time remaining
after the required scope works end-to-end.

---

## 4. Deliverables checklist

- [ ] `accounting_api.py` (verbatim from spec) + your extraction/verification/registration
      code, in Python or TypeScript (justify if neither).
- [ ] `README.md` with the single start command and any setup (e.g., "set
      `ANTHROPIC_API_KEY` in `.env`").
- [ ] `SUBMISSION.md` — copy the template from `TAKE_HOME.md` §"Submission template"
      **exactly**, keep every `##` heading unchanged (it's parsed programmatically), and
      fill in all 8 sections plus the header fields (name, date, hours spent, repo link).
      Target ~3-4 pages; prioritize specificity over length.
- [ ] Demo: a ≤3-minute screen recording or a short sequence of screenshots showing the
      one-command run against the 12 sample invoices and the resulting state of
      `GET /invoices` on the mock API.

**STOP AND ASK ME** before finalizing `SUBMISSION.md`: I need to personally fill in
Name, Submission date, Hours actually spent, and the repo link/how-to-run — draft everything
else, but leave those four fields as placeholders for me, and don't fabricate numbers for
"hours actually spent."

---

## 5. Content you must make sure ends up in SUBMISSION.md

Even though the assistant will draft the document, make sure these specific, evaluable
things are captured (graders are explicitly told to look for them):

- **§1**: distinguish the client's literal ask ("read invoices with AI, enter them
  automatically") from the actual problem (reduce month-end overtime *and* eliminate
  duplicate-payment risk — the latter is more valuable than raw speed).
- **§2**: real open questions — e.g., "what happens when a supplier isn't yet in the
  partner master?", "who is the human reviewer and what's their SLA?", "is there a
  correction workflow if the accounting API rejects after the fact?", "can invoice numbers
  repeat across different physical documents (e.g., corrected re-issues)?" — each paired
  with the assumption made instead of an answer.
- **§3**: an honest built vs. cut list, in the order actually worked, not idealized.
- **§4**: end-to-end flow description, the LLM/OCR choice and why, and what was rejected
  (e.g., "considered a dedicated OCR engine + separate NLP field extraction, rejected
  because a vision LLM handles layout variance and Japanese text in one step with less
  pipeline complexity for only 12 documents").
- **§5**: a concrete example where the model got something wrong (a merged line item, a
  misread hanko/handwritten note, a wrong supplier alias match) and how it was caught.
- **§6**: a literal table of all 12 invoices, whether each registered, and how failures
  (if any) were handled — this should map directly to the error codes in §4 of
  `TAKE_HOME.md`.
- **§7**: cost per invoice (LLM token cost + any OCR cost), projected monthly cost at
  1,000 invoices, processing time per invoice, the first bottleneck at scale (likely:
  vision LLM rate limits, or human review throughput if confidence thresholds are
  conservative), and how a bad registration would be *detected* after the fact (e.g., a
  periodic reconciliation job against `GET /invoices` vs. source documents).
- **§8**: three next steps in priority order with reasoning, not just a wish list.

---

## 6. Guardrails while building

- Never modify `accounting_api.py`'s behavior — the grader runs against the spec as-is.
- Don't fabricate partner codes, tax codes, or amounts if extraction fails — route to
  review instead of guessing, and say so in the logs.
- Keep the LLM API key out of source control (`.env` + `.gitignore`).
- Prefer clarity and a working, well-explained subset over broad but shaky coverage.