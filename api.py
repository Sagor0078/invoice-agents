"""FastAPI wrapper around the extraction + verification pipeline.

POST /extract: upload one invoice (PDF/JPG/PNG), get back the extracted
fields plus verification results (recomputed totals, partner match, and
whether it would auto-register or need human review). Does not call the
accounting API's POST /invoices - nothing gets registered.
"""
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile

from pipeline import config
from pipeline.accounting_client import AccountingClient
from pipeline.document_loader import load_document
from pipeline.gemini_extract import ExtractionError, extract_invoice
from pipeline.normalize import assign_tax_codes, normalize_date, recompute_amounts, verify_against_printed
from pipeline.partner_match import match_partner

app = FastAPI(title="Invoice Extraction API")

SUPPORTED_SUFFIXES = {".pdf", ".jpg", ".jpeg", ".png"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/extract")
async def extract(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(400, f"Unsupported file type {suffix!r}. Use one of {sorted(SUPPORTED_SUFFIXES)}.")

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = Path(tmp.name)

    try:
        doc = load_document(tmp_path)
        try:
            extracted, _usage = extract_invoice(doc)
        except ExtractionError as e:
            raise HTTPException(502, f"Extraction failed: {e}")
    finally:
        tmp_path.unlink(missing_ok=True)

    issue_date = normalize_date(extracted.issue_date_raw)
    due_date = normalize_date(extracted.due_date_raw)
    tax_problems = assign_tax_codes(extracted.lines)

    if tax_problems:
        subtotal = tax_amount = total = None
        mismatch = None
    else:
        subtotal, tax_amount, total, _ = recompute_amounts(extracted.lines)
        mismatch = verify_against_printed(extracted, total)

    match = None
    partner_match_error = None
    try:
        partners = AccountingClient().get_partners()
        match = match_partner(extracted.supplier_name_printed, extracted.supplier_registration_no, partners)
    except Exception as e:
        partner_match_error = f"partner match skipped: {e}"

    review_reasons = []
    if not issue_date or not due_date:
        review_reasons.append(
            f"could not parse a date: issue_date={extracted.issue_date_raw!r} due_date={extracted.due_date_raw!r}"
        )
    review_reasons += tax_problems
    if mismatch:
        review_reasons.append(mismatch)
    if extracted.confidence < config.CONFIDENCE_REVIEW_THRESHOLD:
        review_reasons.append(f"low model confidence ({extracted.confidence:.2f} < {config.CONFIDENCE_REVIEW_THRESHOLD})")
    if extracted.low_confidence_fields:
        review_reasons.append(f"model flagged uncertain fields: {', '.join(extracted.low_confidence_fields)}")
    if match and (not match.partner_code or match.score < config.PARTNER_MATCH_THRESHOLD):
        review_reasons.append(f"no confident supplier match (best score {match.score:.2f})")
    if match and match.conflict_note:
        review_reasons.append(match.conflict_note)

    return {
        "file": file.filename,
        "extraction": {
            "invoice_number": extracted.invoice_number,
            "issue_date": issue_date or extracted.issue_date_raw,
            "due_date": due_date or extracted.due_date_raw,
            "supplier_name_printed": extracted.supplier_name_printed,
            "supplier_registration_no": extracted.supplier_registration_no,
            "lines": [asdict(l) for l in extracted.lines],
            "printed_subtotal": extracted.printed_subtotal,
            "printed_tax_amount": extracted.printed_tax_amount,
            "printed_total_amount": extracted.printed_total_amount,
            "confidence": extracted.confidence,
            "low_confidence_fields": extracted.low_confidence_fields,
            "notes": extracted.notes,
        },
        "verification": {
            "recomputed_subtotal": subtotal,
            "recomputed_tax_amount": tax_amount,
            "recomputed_total_amount": total,
            "partner_match": (
                {
                    "partner_code": match.partner_code,
                    "partner_name": match.partner_name,
                    "score": round(match.score, 2),
                    "method": match.method,
                    "conflict_note": match.conflict_note,
                }
                if match
                else None
            ),
            "partner_match_error": partner_match_error,
            "would_auto_register": not review_reasons,
            "review_reasons": review_reasons,
        },
    }
