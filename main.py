import argparse
import sys
import time
from dataclasses import asdict
from pathlib import Path

from pipeline import cache, config, report
from pipeline.accounting_client import AccountingClient
from pipeline.document_loader import load_document
from pipeline.gemini_extract import ExtractionError, extract_invoice, to_extracted_invoice
from pipeline.models import InvoiceResult
from pipeline.normalize import assign_tax_codes, normalize_date, recompute_amounts, verify_against_printed
from pipeline.partner_match import match_partner

API_ERROR_STATUS = {  # accounting-API error code -> our result status
    "PARTNER_NOT_FOUND": "needs_review",
    "UNKNOWN_TAX_CODE": "needs_review",
    "DUE_DATE_BEFORE_ISSUE_DATE": "needs_review",
    "AMOUNT_MISMATCH": "needs_review",
    "VALIDATION_ERROR": "needs_review",
}


def wait_for_api(client: AccountingClient, attempts: int = 20, delay: float = 0.5) -> None:
    for _ in range(attempts):
        try:
            client.health()
            return
        except Exception:
            time.sleep(delay)
    raise RuntimeError(f"Accounting API at {config.ACCOUNTING_API_BASE} did not come up in time")


def process_invoice(path: Path, partners: list[dict], client: AccountingClient, use_cache: bool, usage_totals: dict) -> InvoiceResult:
    file_name = path.name

    # --- 1. Extraction (cached by file content hash: a second run over the
    #        same file never re-spends an LLM call) -----------------------
    cached = cache.load(path) if use_cache else None
    if cached:
        extracted = to_extracted_invoice(cached["extracted"])
        usage_totals["cached_calls"] += 1
    else:
        try:
            doc = load_document(path)
            extracted, usage = extract_invoice(doc)
        except ExtractionError as e:
            return InvoiceResult(file=file_name, status="failed", reason=f"extraction failed: {e}")
        except Exception as e:
            return InvoiceResult(file=file_name, status="failed", reason=f"unexpected error reading/extracting document: {e}")
        cache.save(path, extracted.raw_model_json, usage)
        usage_totals["live_calls"] += 1
        usage_totals["prompt_tokens"] += usage.get("promptTokenCount", 0)
        usage_totals["output_tokens"] += usage.get("candidatesTokenCount", 0)
        usage_totals["thinking_tokens"] += usage.get("thoughtsTokenCount", 0)

    # --- 2. Deterministic checks, before ever calling the accounting API --
    issue_date = normalize_date(extracted.issue_date_raw)
    due_date = normalize_date(extracted.due_date_raw)
    if not issue_date or not due_date:
        return InvoiceResult(
            file=file_name, status="needs_review",
            reason=f"could not parse a date: issue_date={extracted.issue_date_raw!r} due_date={extracted.due_date_raw!r}",
            extraction=extracted,
        )

    tax_problems = assign_tax_codes(extracted.lines)
    if tax_problems:
        return InvoiceResult(
            file=file_name, status="needs_review",
            reason="; ".join(tax_problems),
            extraction=extracted,
        )

    subtotal, tax_amount, total, _ = recompute_amounts(extracted.lines)
    mismatch = verify_against_printed(extracted, total)
    if mismatch:
        return InvoiceResult(
            file=file_name, status="needs_review", reason=mismatch,
            extraction=extracted, subtotal=subtotal, tax_amount=tax_amount, total_amount=total,
        )

    if extracted.confidence < config.CONFIDENCE_REVIEW_THRESHOLD:
        return InvoiceResult(
            file=file_name, status="needs_review",
            reason=f"low model confidence ({extracted.confidence:.2f} < {config.CONFIDENCE_REVIEW_THRESHOLD})",
            extraction=extracted, subtotal=subtotal, tax_amount=tax_amount, total_amount=total,
        )
    if extracted.low_confidence_fields:
        return InvoiceResult(
            file=file_name, status="needs_review",
            reason=f"model flagged uncertain fields: {', '.join(extracted.low_confidence_fields)}",
            extraction=extracted, subtotal=subtotal, tax_amount=tax_amount, total_amount=total,
        )

    match = match_partner(extracted.supplier_name_printed, extracted.supplier_registration_no, partners)
    if not match.partner_code or match.score < config.PARTNER_MATCH_THRESHOLD:
        return InvoiceResult(
            file=file_name, status="needs_review",
            reason=f"no confident supplier match for {extracted.supplier_name_printed!r} (best score {match.score:.2f})",
            extraction=extracted, subtotal=subtotal, tax_amount=tax_amount, total_amount=total,
        )
    if match.conflict_note:
        return InvoiceResult(
            file=file_name, status="needs_review", reason=match.conflict_note,
            extraction=extracted, subtotal=subtotal, tax_amount=tax_amount, total_amount=total,
        )

    # --- 3. Register with the accounting API -------------------------------
    payload = {
        "partner_code": match.partner_code,
        "invoice_number": extracted.invoice_number,
        "issue_date": issue_date,
        "due_date": due_date,
        "currency": "JPY",
        "lines": [
            {
                "description": l.description,
                "quantity": l.quantity,
                "unit": l.unit or "式",
                "unit_price": l.unit_price,
                "amount": l.amount,
                "tax_code": l.tax_code,
            }
            for l in extracted.lines
        ],
        "subtotal": subtotal,
        "tax_amount": tax_amount,
        "total_amount": total,
    }

    status_code, body = client.create_invoice(payload)
    common = dict(
        file=file_name, extraction=extracted, partner_code=match.partner_code, partner_name=match.partner_name,
        invoice_number=extracted.invoice_number, issue_date=issue_date, due_date=due_date,
        subtotal=subtotal, tax_amount=tax_amount, total_amount=total,
    )

    if status_code == 201:
        return InvoiceResult(status="registered", reason="registered", accounting_id=body["data"]["accounting_id"], **common)
    error = body.get("error") or {}
    code = error.get("code", "UNKNOWN")
    if code == "DUPLICATE_INVOICE":
        return InvoiceResult(status="duplicate", reason=error.get("message", "already registered"), **common)
    result_status = API_ERROR_STATUS.get(code, "needs_review")
    return InvoiceResult(status=result_status, reason=f"{code}: {error.get('message', '')} {error.get('details', '')}".strip(), **common)


def main():
    parser = argparse.ArgumentParser(description="Extract, verify, and register the sample invoices.")
    parser.add_argument("--reset", action="store_true", help="delete all registered invoices before running")
    parser.add_argument("--no-cache", action="store_true", help="ignore the extraction cache, re-call the LLM for every invoice")
    args = parser.parse_args()

    client = AccountingClient()
    print(f"Waiting for accounting API at {config.ACCOUNTING_API_BASE} ...")
    wait_for_api(client)

    if args.reset:
        removed = client.delete_all()
        print(f"--reset: cleared {removed} previously registered invoice(s)")

    partners = client.get_partners()
    print(f"Loaded {len(partners)} partners from the accounting master.\n")

    invoice_files = sorted(p for p in config.INVOICES_DIR.iterdir() if p.suffix.lower() in (".pdf", ".jpg", ".jpeg"))
    if not invoice_files:
        print(f"No invoice files found in {config.INVOICES_DIR}", file=sys.stderr)
        sys.exit(1)

    usage_totals = {"live_calls": 0, "cached_calls": 0, "prompt_tokens": 0, "output_tokens": 0, "thinking_tokens": 0}
    results: list[InvoiceResult] = []
    try:
        for path in invoice_files:
            result = process_invoice(path, partners, client, use_cache=not args.no_cache, usage_totals=usage_totals)
            results.append(result)
            print(f"  {result.file:<20} {result.status:<14} {result.reason}")
    except PermissionError as e:
        print(f"\nSTOPPED: {e}", file=sys.stderr)
        sys.exit(2)

    counts = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1

    print("\n--- Summary ---")
    for status in ("registered", "duplicate", "needs_review", "failed"):
        if status in counts:
            print(f"  {status}: {counts[status]}")
    print(f"\nLLM calls this run: {usage_totals['live_calls']} live, {usage_totals['cached_calls']} served from cache")
    if usage_totals["live_calls"]:
        print(
            f"  tokens (live calls only): {usage_totals['prompt_tokens']} prompt + "
            f"{usage_totals['thinking_tokens']} thinking + {usage_totals['output_tokens']} output"
        )

    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = config.OUTPUT_DIR / "summary.json"
    import json
    serializable = []
    for r in results:
        d = asdict(r)
        d.pop("extraction", None)
        serializable.append(d)
    summary_path.write_text(
        json.dumps({"results": serializable, "usage_totals": usage_totals}, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\nWrote {summary_path}")

    review_path = config.OUTPUT_DIR / "review_queue.html"
    report.generate_review_queue_html(results, config.INVOICES_DIR, review_path)
    print(f"Wrote {review_path}")


if __name__ == "__main__":
    main()
