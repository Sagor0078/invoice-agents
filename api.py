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
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

import review
from pipeline import config
from pipeline.accounting_client import AccountingClient
from pipeline.document_loader import load_document, render_thumbnail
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


@app.get("/review", response_class=HTMLResponse)
def review_queue(msg: str | None = None, ok: bool = True):
    partners = AccountingClient().get_partners()
    return review.render_review_page(review.queue_items(), partners, msg, ok)


@app.get("/review/image/{file_name}")
def review_image(file_name: str):
    path = config.INVOICES_DIR / file_name
    if not path.is_file():
        raise HTTPException(404, f"No such invoice file: {file_name}")
    image_bytes, mime_type = render_thumbnail(path)
    return Response(content=image_bytes, media_type=mime_type)


@app.post("/review/{file_name}/register")
def review_register(
    file_name: str,
    partner_code: str = Form(...),
    invoice_number: str = Form(...),
    issue_date: str = Form(...),
    due_date: str = Form(...),
    subtotal: int = Form(...),
    tax_amount: int = Form(...),
    total_amount: int = Form(...),
):
    result = review.get_result(file_name)
    extraction = review.get_extraction(file_name)
    if result is None or extraction is None:
        return RedirectResponse(f"/review?ok=0&msg={quote('No cached extraction for this file - cannot register.')}", status_code=303)

    payload = {
        "partner_code": partner_code,
        "invoice_number": invoice_number,
        "issue_date": issue_date,
        "due_date": due_date,
        "currency": "JPY",
        "lines": review.lines_payload(extraction),
        "subtotal": subtotal,
        "tax_amount": tax_amount,
        "total_amount": total_amount,
    }

    status_code, body = AccountingClient().create_invoice(payload)
    if status_code == 201:
        review.update_result(
            file_name,
            status="registered",
            reason="registered via review UI",
            accounting_id=body["data"]["accounting_id"],
            partner_code=partner_code,
            invoice_number=invoice_number,
            issue_date=issue_date,
            due_date=due_date,
            subtotal=subtotal,
            tax_amount=tax_amount,
            total_amount=total_amount,
        )
        msg = f"{file_name}: registered as {body['data']['accounting_id']}"
        return RedirectResponse(f"/review?ok=1&msg={quote(msg)}", status_code=303)

    error = body.get("error") or {}
    if error.get("code") == "DUPLICATE_INVOICE":
        review.update_result(file_name, status="duplicate", reason=error.get("message", "already registered"))
        msg = f"{file_name}: already registered (duplicate) - removed from queue"
        return RedirectResponse(f"/review?ok=1&msg={quote(msg)}", status_code=303)

    msg = f"{file_name}: still rejected - {error.get('code')}: {error.get('message', '')}"
    review.update_result(file_name, reason=msg)
    return RedirectResponse(f"/review?ok=0&msg={quote(msg)}", status_code=303)


@app.post("/review/{file_name}/reject")
def review_reject(file_name: str):
    review.update_result(file_name, status="rejected", reason="rejected by reviewer")
    return RedirectResponse(f"/review?ok=1&msg={quote(f'{file_name}: rejected')}", status_code=303)
