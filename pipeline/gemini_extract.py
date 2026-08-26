import base64
import json
import time

import requests

from . import config
from .document_loader import LoadedDocument
from .models import ExtractedInvoice, LineItem

PROMPT = """You are extracting structured data from a Japanese business invoice \
(請求書 / 御請求書) issued by a supplier to Sample Trading Co., Ltd. (株式会社サンプル商事).

Field label glossary you will encounter on the document:
請求書番号 = invoice number, 発行日 = issue date, お支払期日 = due date,
品名・摘要 = line item description, 数量 = quantity, 単位 = unit, 単価 = unit price,
金額 = line amount, 小計 = subtotal, 消費税 = consumption tax, 税率 = tax rate,
合計 / 御請求金額 = total, 登録番号 = supplier's tax registration number.

Extract every field of the schema exactly as printed on the document. Rules:
- Dates: output as YYYY-MM-DD. The document may show them as "2026年1月7日" or
  "2026/01/18" - convert either form.
- Amounts: integers only, no currency symbols, no commas, no decimals (JPY has none).
- Tax rate: some invoices print one blanket rate for the whole invoice (e.g. a line
  reading "消費税 10%（対象304,000）" near the subtotal); others print a rate per line
  item. If only a blanket rate is shown, apply it to every line's tax_rate_percent.
  If a line item appears exempt or a different rate applies to it specifically, use
  that line's own rate instead.
- Ignore anything that is clearly a handwritten stamp, received-marking, or staff
  annotation added after the invoice was issued (e.g. a date + initials scrawled in a
  corner, a hanko stamp) - it is not invoice data. Mention it in "notes" if present,
  but do not let it affect the extracted fields.
- If a field is genuinely illegible, unclear, or ambiguous (poor scan quality,
  handwriting, smudged digits), still give your best-guess value but add that field's
  name to low_confidence_fields.
- confidence is your overall 0.0-1.0 self-assessment of how much you trust this
  extraction as a whole. Use lower values for scans with handwriting, poor image
  quality, or any field you had to guess at.
- printed_subtotal / printed_tax_amount / printed_total_amount are the values as
  printed on the document itself (do not compute them yourself) - use null only if a
  particular one is genuinely not printed anywhere on the document.
- Some invoices span multiple pages (marked "--- page N of M ---" below, or with a
  "1/2" style page marker, or "（明細つづき）" meaning "continued"). Combine the line
  items from every page into a single lines list, in order. Totals, the due date, and
  the tax breakdown are usually printed once, often on the last page - use whichever
  page actually shows them.

Respond with JSON matching the provided schema only."""

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "invoice_number": {"type": "string"},
        "issue_date": {"type": "string"},
        "due_date": {"type": "string"},
        "supplier_name_printed": {"type": "string"},
        "supplier_registration_no": {"type": "string", "nullable": True},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "quantity": {"type": "integer", "nullable": True},
                    "unit": {"type": "string", "nullable": True},
                    "unit_price": {"type": "integer", "nullable": True},
                    "amount": {"type": "integer"},
                    "tax_rate_percent": {"type": "integer", "nullable": True},
                },
                "required": ["description", "quantity", "unit", "unit_price", "amount", "tax_rate_percent"],
            },
        },
        "printed_subtotal": {"type": "integer", "nullable": True},
        "printed_tax_amount": {"type": "integer", "nullable": True},
        "printed_total_amount": {"type": "integer"},
        "confidence": {"type": "number"},
        "low_confidence_fields": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
    },
    "required": [
        "invoice_number", "issue_date", "due_date", "supplier_name_printed",
        "supplier_registration_no", "lines", "printed_subtotal", "printed_tax_amount",
        "printed_total_amount", "confidence", "low_confidence_fields", "notes",
    ],
}


class ExtractionError(Exception):
    pass


def extract_invoice(doc: LoadedDocument) -> tuple[ExtractedInvoice, dict]:
    """Calls Gemini on a loaded document and returns (parsed invoice, raw API usage)."""
    parts = [{"text": PROMPT}]
    if doc.mode == "text":
        parts.append({"text": f"--- Document text ---\n{doc.text}"})
    else:
        multi_page = len(doc.images) > 1
        for i, (image_bytes, mime_type) in enumerate(doc.images):
            if multi_page:
                parts.append({"text": f"--- page {i + 1} of {len(doc.images)} ---"})
            parts.append({
                "inline_data": {
                    "mime_type": mime_type,
                    "data": base64.b64encode(image_bytes).decode("ascii"),
                }
            })

    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }

    url = f"{config.GEMINI_API_BASE}/models/{config.GEMINI_MODEL}:generateContent"
    headers = {"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"}

    # Transient overload/rate-limit errors are common on shared model
    # endpoints and are worth a couple of short retries before giving up
    # and routing the invoice to human review.
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        resp = requests.post(url, headers=headers, data=json.dumps(body), timeout=90)
        payload = resp.json()
        if resp.status_code == 200:
            break
        if resp.status_code in (429, 503) and attempt < max_attempts:
            time.sleep(2 * attempt)
            continue
        raise ExtractionError(f"Gemini API error {resp.status_code}: {payload}")

    try:
        candidate = payload["candidates"][0]
        text_out = "".join(p.get("text", "") for p in candidate["content"]["parts"])
        data = json.loads(text_out)
    except (KeyError, IndexError, json.JSONDecodeError) as e:
        raise ExtractionError(f"Could not parse Gemini response: {e}: {payload}")

    usage = payload.get("usageMetadata", {})
    return to_extracted_invoice(data), usage


def to_extracted_invoice(data: dict) -> ExtractedInvoice:
    lines = [
        LineItem(
            description=item["description"],
            quantity=item.get("quantity"),
            unit=item.get("unit"),
            unit_price=item.get("unit_price"),
            amount=item["amount"],
            tax_rate_percent=item.get("tax_rate_percent"),
        )
        for item in data["lines"]
    ]
    return ExtractedInvoice(
        invoice_number=data["invoice_number"],
        issue_date_raw=data["issue_date"],
        due_date_raw=data["due_date"],
        supplier_name_printed=data["supplier_name_printed"],
        supplier_registration_no=data.get("supplier_registration_no"),
        lines=lines,
        printed_subtotal=data.get("printed_subtotal"),
        printed_tax_amount=data.get("printed_tax_amount"),
        printed_total_amount=data["printed_total_amount"],
        confidence=data["confidence"],
        low_confidence_fields=data.get("low_confidence_fields", []),
        notes=data.get("notes", ""),
        raw_model_json=data,
    )
