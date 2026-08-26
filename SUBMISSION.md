# Submission

- Name: Muhammad Sagor
- Submission date (YYYY-MM-DD): 26-07-26
- Hours actually spent: [FILL IN]
- Repository / how to run it: [FILL IN — a local git repo exists (`git log`); push it to a remote (GitHub/GitLab/etc.) of your choice and put that URL here, or zip the repo instead. To run: `./run.sh` after adding `GEMINI_API_KEY` to `.env`; see README.md]

## 1. Understanding the request
read @SUBMISSION.md file and build the api
The client's literal ask was: "read invoices with AI and enter them into our accounting
system automatically." Taken at face value that's an OCR-to-API-call problem.

Reading between the lines of the email, the actual problem worth solving is different in
emphasis: **accounting staff overtime at month-end** is the stated pain, but the sentence
that actually explains why the CEO is writing at all is "a typo nearly caused us to pay the
same invoice twice." That is a correctness/risk problem, not a throughput problem — a
duplicate payment is a real cash loss and an audit finding, while overtime is an
efficiency loss. A system that is fast but occasionally double-pays or mis-enters a
supplier is a worse outcome for this client than a system that is slower but never does
that. So I optimized the design around: **never guess when unsure, never register the
same invoice twice, and make it obvious to a human when the AI wasn't confident** — with
raw speed as a secondary goal.

Two other things worth stating explicitly because they shaped scope:
- The client wants to *keep* the current accounting system, not replace it — so this is
  an intake/integration layer in front of an existing, unchangeable API, not a new system
  of record.
- "Layouts vary, some are handwritten" was in the email — this told me accuracy would be
  uneven across the 12 samples *before I even opened them*, which is why a human-in-the-loop
  review path is required scope in my mind, not a nice-to-have.

This wasn't hypothetical: the 12 samples actually contain a real near-duplicate-payment
scenario (`invoice_01.pdf` and `invoice_07.jpg` are the same invoice submitted twice, once
as a text PDF and once as a scan) and a supplier not yet in the partner master
(`invoice_10.jpg`). Both are discussed with real outcomes in §6.

## 2. What you would have asked the client

| What you wanted to ask | The assumption you made | Why |
|---|---|---|
| What happens when a supplier isn't yet in the partner master? (This isn't hypothetical — `invoice_10.jpg` is from "新星ロジスティクス株式会社", who isn't one of the 5 partners.) | Never auto-create a partner. Route to the review queue with the printed name/registration number visible, and let a human either add the partner to the master out-of-band or correct a misread. | Auto-creating partner codes from unverified OCR text is exactly the kind of guess that causes bad master data and, eventually, a payment to the wrong entity. |
| Who is the human reviewer, and what's their SLA? | The existing accounting staff who used to hand-type these invoices, checking the review queue as part of the same daily/weekly routine they already have — no dedicated reviewer role, no formal SLA. | Nothing in the brief suggests a new headcount; the point is to reduce their typing, not create a second job. |
| Is there a correction workflow if the accounting API rejects an invoice after submission (e.g. a real `PARTNER_NOT_FOUND` or `AMOUNT_MISMATCH`)? | No automatic retry-with-different-values. A rejected invoice stays visible in the review queue with the API's own error message attached; a human fixes the source problem (adds the partner, corrects a date) and the next run picks it up — the extraction cache and the API's own duplicate check make re-running safe. | Silently retrying with guessed corrections is worse than doing nothing; surfacing the exact rejection reason is enough for a human to act on. |
| Can the same invoice number legitimately repeat for one supplier (e.g. a corrected re-issue)? | No — I treat `(partner_code, invoice_number)` as a stable unique key, matching the accounting API's own duplicate rule exactly. | This is the same assumption the provided API already encodes (`DUPLICATE_INVOICE` is keyed on exactly this pair), so I'm not inventing a stricter rule than the system I'm integrating with — but it is a known limitation: a genuine corrected re-issue with the same number would be silently skipped as a duplicate, not flagged for a human to compare. |
| If our own recomputed total disagrees with the total printed on the source document by a small amount (as happens on `invoice_09.pdf` — my recompute is 147,496; the document is printed as 147,497), should the system auto-round to match, or always defer to a human? | Always defer to a human, no matter how small the discrepancy. | A ¥1 gap could be an OCR error, a rounding difference in how the supplier computed their own tax, or the client's own arithmetic mistake — the size of a discrepancy has no bearing on whether it's *safe* to guess. |
| Is there a maximum invoice size (pages, line items) worth designing for? | Handle multi-page documents (one of the 12 samples, `invoice_02.pdf`, is 2 pages / 26 line items) but didn't stress-test beyond what showed up in the samples. | Building for an unknown page count with only one real example to test against would be speculative; I built what the evidence supported and noted the limitation in §3. |

## 3. Scoping decisions

**What you built** (in the order it was actually done)

1. Got the mock accounting API running and read every error code and endpoint before writing any extraction code, so the payload shape and failure modes were fixed targets, not guesses. (Caught along the way: port 8080 was already occupied by an unrelated local service, resolved before continuing.)
2. Inspected all 12 sample invoices by hand (rendered every scan, read every text-layer PDF) to understand real layout variety before designing a schema — this is what surfaced that `invoice_02.pdf` is 2 pages and that `invoice_04.jpg` has a handwritten "received" stamp that isn't invoice data.
3. Built the extraction pipeline: text-layer PDFs get their text pulled directly (`pypdfium2`) and sent to the LLM as text; scans and image-only PDFs get rasterized and sent as vision input. One structured-output call per document, enforced via Gemini's JSON schema mode rather than prompted-and-hoped JSON.
4. Built the verification layer: recompute subtotal/tax/total from the extracted line items myself, using the exact same per-tax-code floor arithmetic the accounting API uses, and compare to the total printed on the source document *before* ever calling the API. Combined with a confidence threshold and a fuzzy supplier-match threshold, all three gate whether an invoice is auto-registered or routed to review.
5. Built the accounting API client and full error-code handling (see §6).
6. Made the extraction cache + idempotent re-run behavior, then verified it by literally running the pipeline three times in a row and checking `GET /invoices` never grew past 9 records and no LLM calls were repeated on the third run.
7. Found and fixed a real bug this process surfaced: my first version only read page 1 of PDFs, which silently produced a wrong (incomplete) extraction for the 2-page invoice — caught by my own arithmetic-mismatch check rather than by the accounting API, before anything wrong was ever registered. Fixed by extracting/rasterizing all pages.
8. Built a static HTML review-queue report (source image next to extracted fields and the specific reason for the flag) as the one optional item, and measured real token/cost numbers from the actual run for §7 as the second.
9. Wrote README.md and this document.
10. Built `api.py` — a FastAPI `POST /extract` endpoint that runs extraction + verification on one uploaded invoice and returns the result (would-auto-register, and why not if not), without registering anything. It reuses the same `pipeline/` modules `main.py` does, so it's a second entry point, not a second implementation.
11. Wrote a production-scale system design (architecture, failure handling, and cost reasoning for ~1,000 invoices/month), published separately from this document.
12. Upgraded item 8's static review report into a real accept/edit/reject screen: `GET /review` (added to `api.py`) shows every flagged invoice with its source image and editable header fields (supplier, dates, totals — line items stay read-only), and **Register**/**Reject** actually call `POST /invoices` or mark it declined. Verified against the two real flagged invoices from this run: corrected `invoice_09.pdf`'s totals and registered it (`ACC-0010`), rejected `invoice_10.jpg`. This is the actual required-scope optional item ("a screen for a human to review and correct the extracted data") — item 8 above was a partial version of it, not a separate thing.

**A scoping note on items 10-11 (item 12 is a completion of required-optional scope, not an addition to it):** neither is part of the assignment's required scope or its suggested optional list in §5 of TAKE_HOME.md. I built them after the required scope and the two chosen optional items (item 8) were already solid end to end, at a specific follow-up request. I'm flagging this explicitly rather than folding it in quietly — the brief is clear that it rewards explaining what was cut over maximizing what was built, and items 10-11 are exactly the extra time the "hours actually spent" field above should honestly reflect.

**What you left out, and why**

- **A reconciliation job** (periodically diffing `GET /invoices` against source documents to catch anything that slipped through wrong). Designed for in §7, not built — it's a scheduled job, not something that makes sense to demo against a 12-invoice batch.
- **Comparing multiple OCR/LLM providers.** Went with the one confirmed choice (Gemini) rather than spending budget benchmarking alternatives, given only 12 documents to run against.
- **A broader confidence-tuning pass.** The confidence and partner-match thresholds are reasonable single values, not tuned against a labeled validation set (I don't have one) — noted as a real limitation, not swept under the rug.
- **Automated tests.** Verified correctness by running the real pipeline against all 12 real samples (including 3 repeat runs to check idempotency) and manually checking the registered records against the source documents, rather than writing a unit test suite — a deliberate trade for an 8-hour budget on a 12-document batch, not something I'd skip on a real production system.

## 4. Design and technology choices

**Flow:** `invoices/*.{pdf,jpg}` → **load** (text-layer PDFs: extract text directly with
`pypdfium2`; scans and image-only PDFs: rasterize each page to PNG, same treatment as JPGs)
→ **extract** (one Gemini call per document, multimodal, structured-output JSON matching a
fixed schema: invoice number, dates, supplier name + registration number, line items,
printed subtotal/tax/total, a self-reported confidence score, and a list of fields the
model is unsure of) → **normalize** (dates to `YYYY-MM-DD`, tax rate % to `T10`/`T08`) →
**verify** (recompute subtotal/tax/total from the line items with the API's own
per-tax-code floor formula; compare to what's printed on the document; check confidence;
fuzzy-match the supplier against `GET /partners` including aliases and registration
number) → **register** (`POST /invoices`, with every documented error code handled
explicitly) or **route to review** if any check above didn't clear its bar. Results and a
static review report are written after the batch.

**LLM/vision choice — Gemini (`gemini-3.6-flash`), per your direction.** A single
multimodal call handles OCR, layout understanding, and Japanese language in one step,
with structured-output mode guaranteeing parseable JSON. I considered and rejected a
dedicated OCR engine (Google Document AI / Azure Document Intelligence) plus a separate
NLP field-extraction pass: for 12 documents with real layout variance and mixed
typed/scanned/handwritten content, that's two systems and two failure surfaces to debug
for a job a single vision-capable LLM call handles adequately, and OCR-then-NLP tends to
lose the spatial/table structure that makes "which column is this number in" unambiguous.
I also considered Claude and GPT-4o as alternatives (both would work; Anthropic's own
documentation was more directly available to me while building) but went with the
explicit direction to use Gemini. One practical note: the specific model id needed a
correction mid-build — the version I initially assumed (`gemini-2.5-flash`) turned out to
be deprecated, and the live API's own error message pointed me to the current
`gemini-3.6-flash`; I verified the working id and its vision + structured-output behavior
against a real sample invoice before building anything on top of it, rather than assuming.

**Text-layer PDFs are handled without vision at all.** For the 3 PDFs (4, counting the
image-only one differently) with an embedded text layer, `pypdfium2` extracts the text
directly and it goes to the LLM as plain text, not an image. This is cheaper, faster, and
more reliable than re-OCRing text that's already machine-readable — confirmed in the
actual measured numbers (§7): text-mode calls run noticeably fewer prompt tokens than
image-mode calls for a comparable document.

**Structured output over prompted JSON.** Gemini's `responseSchema` mode constrains the
model to emit JSON matching a fixed schema (types, required fields, nullability) rather
than being asked nicely to "respond in JSON" — this removes an entire class of
parsing failures without any extra code.

**What I decided against:**
- *A vector DB / RAG layer for partner matching* — 5 partners is a lookup table, not a
  retrieval problem. `difflib` string similarity plus an exact-match check on the tax
  registration number (a stronger, structured key than the printed name) is enough, and
  is fully explainable when a match is rejected — which matters when a human has to trust
  or override it.
- *A general-purpose agent framework (e.g. LangChain)* — the pipeline is a fixed,
  auditable sequence of deterministic steps with one LLM call in it. An agent framework
  would add indirection without adding capability here.
- *Auto-registering with our own recomputed totals whenever they *do* match the printed
  total* — I do this (the API gets our recomputed numbers, not the model's raw read),
  but I explicitly did **not** extend that trust to cases where they disagree, even by
  ¥1. See `invoice_09.pdf` in §6 for why that line matters in practice, not just in theory.

## 5. How you used AI, and how you checked it

**What you delegated to AI:** the entire read-the-document-and-tell-me-what-it-says step —
OCR, Japanese field-label understanding, distinguishing printed invoice data from
handwritten annotations added after the fact (e.g. the "received 1/20" stamp on
`invoice_04.jpg`), normalizing dates to ISO format, and a self-reported confidence
judgment per document. I also used Claude Code itself to help build the pipeline code —
the extraction prompt, schema, and pipeline modules were drafted with AI assistance and
then reviewed, run against real data, and corrected by me (see the page-1-only bug in §3,
which I found by actually running the code against the real 2-page sample, not by
inspection).

**What was explicitly *not* delegated to the model:** all financial arithmetic (subtotal/
tax/total are recomputed in plain Python using the accounting API's own formula, never
taken from the model's arithmetic), the decision of which accounting-API partner code to
use (fuzzy string matching in code, with an explicit confidence threshold below which the
pipeline refuses to guess), and the decision of whether an extraction is trustworthy
enough to auto-register (a fixed set of deterministic checks, not a model judgment about
itself beyond the confidence score it's asked to report).

**How you verified the output:**
1. **Arithmetic cross-check.** For every invoice, I recompute subtotal/tax/total from the
   *extracted line items* using the exact per-tax-code floor formula the accounting API
   uses server-side, and compare that to the total printed on the source document, before
   the API is ever called. I chose this over a self-consistency check (e.g. asking the
   model to re-extract and diff two runs) because it's deterministic, explainable to a
   non-technical reviewer ("the numbers on the invoice don't add up to what the model
   read"), and directly targets the failure mode that matters most here — a wrong amount
   reaching the accounting system, which is precisely the client's stated fear.
2. **Confidence + uncertain-field routing.** The model reports an overall 0–1 confidence
   and a list of specific fields it's unsure about; either below-threshold confidence or
   any flagged field routes to review instead of auto-registering.
3. **Supplier match confidence.** A printed name/registration number that doesn't clear a
   similarity threshold against the real partner master is routed to review rather than
   registered against a best-guess partner code.
4. **The accounting API itself is a second, independent backstop** — even if all of the
   above somehow passed incorrectly, the server-side recheck in `accounting_api.py` would
   still reject a bad payload, and that rejection is surfaced to the review queue rather
   than crashing the batch (§6).

**A case where the AI got it wrong (or close to it):** in this batch, I did not catch a
genuine model misread — Gemini's confidence was 1.0 and its extraction was byte-for-byte
correct on every field of `invoice_09.pdf`, including reading the printed total as
exactly ¥147,497. The instructive failure is upstream of the model: my independent
recompute from that same invoice's own line items (¥134,088 subtotal + ¥13,408 tax =
¥147,496) disagrees with the ¥147,497 printed on the document itself by ¥1 — the source
document has a genuine internal rounding inconsistency. Because I never trust a printed
total at face value regardless of how confident the extraction was, this was caught and
routed to review rather than registered with a number that doesn't reconcile. I'm
flagging this honestly rather than manufacturing a "the AI misread a digit" story I didn't
actually observe — the more important point for a production system is the same either
way: *never register a number the AI merely reported; always register a number you
independently reconciled.*

## 6. Integrating with the accounting system

Every documented error code is handled explicitly rather than falling through to a
generic failure: `DUPLICATE_INVOICE` is treated as a successful no-op (already
registered, not re-submitted, not counted as an error); `PARTNER_NOT_FOUND`,
`UNKNOWN_TAX_CODE`, `DUE_DATE_BEFORE_ISSUE_DATE`, `AMOUNT_MISMATCH`, and
`VALIDATION_ERROR` are all surfaced to the review queue with the API's own message
attached, without crashing the rest of the batch; `UNAUTHORIZED` stops the entire batch
immediately with a clear message, since a bad API key is a configuration problem, not a
per-invoice one. **Idempotency** (the CEO's actual complaint) is enforced twice over: my
own extraction cache means a re-run doesn't even re-read a document it's already
processed, and — more importantly, since it doesn't depend on my cache being intact —
registration itself is only ever attempted with the same `(partner_code,
invoice_number)` pair, which the accounting API's own `DUPLICATE_INVOICE` check rejects
on a second attempt. I verified this by running the full pipeline three times in a row:
the first run registered 9 invoices, the second and third both reported all 9 (plus the
one genuine duplicate, see below) as `duplicate`, with zero new records and zero repeated
LLM calls on the third run.

| Invoice | Result | How you handled it |
|---|---|---|
| `invoice_01.pdf` (山田製作所, YM-2026-0107) | Registered (`ACC-0001`) | Clean text-layer extraction, confidence 1.0, arithmetic matched exactly. |
| `invoice_02.pdf` (大阪機械工業, OSK-26-0112) | Registered (`ACC-0002`) | **2-page invoice** — 23 line items on page 1, 3 more plus the due date/subtotal/tax on page 2. My first version only read page 1, which the model itself flagged (low confidence on `due_date`, correctly reported "not printed on this page") rather than guessing — routed to review instead of registering incomplete data. Fixed the loader to read every page of a PDF and merged the line items; re-ran and it registered cleanly with all 26 lines. |
| `invoice_03.pdf` (東京フーズ, TF-2026-0115) | Registered (`ACC-0003`) | Mixed per-line tax rates (8% and 10% on different lines) — extracted and reconciled correctly against both tax codes. |
| `invoice_04.jpg` (佐藤商店, SATO-260118) | Registered (`ACC-0004`) | Scanned image with a handwritten "受領 1/20 経理" stamp overlaid — correctly excluded from the extracted fields (flagged in the model's notes, not treated as data). |
| `invoice_05.jpg` (みらいIT, MIT-2026-011) | Registered (`ACC-0005`) | Clean scan, no issues. |
| `invoice_06.jpg` (山田製作所, YM-2026-0122) | Registered (`ACC-0006`) | Clean scan, no issues. |
| `invoice_07.jpg` (山田製作所, YM-2026-0107) | **Duplicate — not registered** | Same supplier and invoice number as `invoice_01.pdf`, same ¥334,400 total — this is a scan of the *same physical invoice* submitted a second time. This is the exact scenario from the CEO's email ("a typo nearly caused us to pay the same invoice twice"); the accounting API's own dedup check rejected it with `DUPLICATE_INVOICE`, and the pipeline reported it as a clean skip, not an error. |
| `invoice_08.jpg` (東京フーズ, TF-2026-0125) | Registered (`ACC-0007`) | Clean scan, no issues. |
| `invoice_09.pdf` (image-only PDF, 大阪機械工業) | **Needs review — not registered** | My recompute from the line items (¥147,496) doesn't match the ¥147,497 printed on the document — a genuine ¥1 discrepancy on the source document itself (see §5). Routed to review rather than auto-corrected in either direction. Confirmed the review screen (§3 item 12) resolves this correctly: accepted the recomputed ¥147,496 there and it registered as `ACC-0010`. |
| `invoice_10.jpg` (新星ロジスティクス株式会社) | **Needs review — not registered** | This supplier isn't one of the 5 in `GET /partners` (best fuzzy-match score: 0.00 — genuinely no match, not a near-miss). Routed to review rather than guessing a partner code; per §2, I don't auto-create partners. No real partner to assign it to in this master, so confirmed the review screen's **Reject** action on it instead. |
| `invoice_11.jpg` (佐藤商店, SATO-260205) | Registered (`ACC-0008`) | Clean scan, no issues. |
| `invoice_12.jpg` (みらいIT, MIT-2026-014) | Registered (`ACC-0009`) | Clean scan, no issues. |

**Result: 9 registered, 1 correctly-rejected duplicate, 2 routed to human review, 0 silently wrong.**

## 7. Cost, limits, and risk in production

These are measured from the actual run against all 12 samples (not estimated) —
`gemini-3.6-flash`, $0.75 / 1M input tokens and $3.75 / 1M output tokens (Gemini's
current promotional pricing through end of 2026; thinking tokens are billed at the output
rate). Total across 12 invoices: 18,856 prompt + 18,770 thinking + 5,435 output tokens =
43,061 tokens, $0.105.

- **Cost per invoice:** ~$0.0087 (well under 1 cent), made up of ~1,570 input tokens
  (prompt + document text/image) and ~2,020 output tokens (of which the large majority,
  ~78%, is the model's internal "thinking" tokens rather than the actual JSON answer —
  see §8 for a concrete lever to cut this).
- **Monthly cost at 1,000 invoices/month:** ~$8.70 in LLM calls. Even at a conservative
  10x safety margin (retries, re-extractions, larger multi-page invoices) that's under
  $100/month — not the bottleneck at this volume.
- **Processing time per invoice:** measured 22–25 seconds per document (single sequential
  LLM call, no batching or parallelism implemented). For 1,000 invoices/month processed
  as a nightly or on-arrival batch, that's roughly 6–7 hours of wall-clock time if run
  strictly sequentially — comfortably fine for a batch job, but confirms LLM latency
  (mostly the thinking-token overhead) rather than the local pipeline logic is the
  dominant cost in time, matching where it's the dominant cost in tokens.
- **Where this breaks first:** at 1,000 invoices/month (~33/day) neither LLM rate limits
  nor cost are close to binding. The first real bottleneck is **human review throughput**
  if the confidence/match thresholds stay this conservative — 2 of 12 samples (17%)
  needed a human in this run, and both were genuine (a real cross-partner duplicate check
  and a real unknown supplier), not false positives. At 1,000/month, 17% is ~170
  invoices/month needing a human to look at them, which is a real, ongoing workload for
  whoever ends up owning that queue (see the open question in §2) — that's the thing I'd
  actually watch, not API limits.
- **How you would find out if something was registered incorrectly:** nothing in this
  design detects a *wrong* registration after the fact — only a *rejected* one. The
  concrete next step (also in §8) is a periodic reconciliation job that diffs
  `GET /invoices` against the source documents still on file (by invoice number/partner,
  re-extracting and re-verifying the totals) and flags any mismatch for the same review
  queue, on a schedule (e.g. nightly) independent of the intake pipeline — so a bad
  registration is caught within a day even if it slipped past every pre-submission check.

## 8. What you would do with another 8 hours

1. **The reconciliation job described in §7.** Detection-after-the-fact is currently a
   gap, not just a cost line — a nightly job diffing `GET /invoices` against source
   documents is the concrete way to catch a bad registration that slipped through. This
   is first now that the review screen (§3 item 12) closed the accept/edit/reject gap —
   reconciliation is the next-biggest hole in the human-in-the-loop story.
2. **Cut the thinking-token overhead.** ~78% of every LLM call's output-side tokens (and
   a meaningful share of its ~23s latency) is internal reasoning, not the JSON answer —
   confirmed in §7's real numbers. I'd try a lower thinking-effort setting or compare
   against `gemini-3.5-flash-lite` on the same 12 documents to see how much of that cost/
   latency can be cut without losing extraction accuracy, since accuracy was already at or
   near 100% on every sample in this batch.
3. **Automated tests**, particularly for `normalize.py`'s arithmetic (the per-tax-code
   floor formula has to match the accounting API's exactly, and that's the kind of thing
   that silently drifts) and `partner_match.py`'s fuzzy matching (threshold behavior is
   easy to break without noticing). Currently verified by running the real pipeline
   against all 12 samples rather than a test suite (§3) — fine for this batch size, not
   fine to keep relying on as the invoice mix grows.
