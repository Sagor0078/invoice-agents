import base64
import html
from pathlib import Path

from .document_loader import render_thumbnail
from .models import InvoiceResult

_STYLE = """
body { font-family: -apple-system, Helvetica, Arial, sans-serif; margin: 2rem; background: #f7f7f8; color: #1a1a1a; }
h1 { font-size: 1.4rem; }
.summary { margin-bottom: 1.5rem; color: #444; }
.card { display: flex; gap: 1.5rem; background: white; border: 1px solid #ddd; border-radius: 8px;
        padding: 1rem; margin-bottom: 1.5rem; }
.card img { max-width: 340px; border: 1px solid #ccc; }
.card .fields { flex: 1; }
.badge { display: inline-block; padding: 0.15rem 0.6rem; border-radius: 12px; font-size: 0.8rem;
         font-weight: 600; color: white; }
.badge.needs_review { background: #b8860b; }
.badge.failed { background: #b00020; }
.reason { background: #fff4e5; border-left: 3px solid #b8860b; padding: 0.5rem 0.8rem; margin: 0.5rem 0; }
table.fields { border-collapse: collapse; font-size: 0.9rem; }
table.fields td { padding: 2px 8px 2px 0; vertical-align: top; }
table.fields td.k { color: #666; white-space: nowrap; }
.actions { margin-top: 0.8rem; font-size: 0.85rem; color: #666; }
"""


def _field_rows(result: InvoiceResult) -> str:
    ext = result.extraction
    rows = [
        ("file", result.file),
        ("invoice_number", ext.invoice_number if ext else result.invoice_number),
        ("issue_date (raw)", ext.issue_date_raw if ext else None),
        ("due_date (raw)", ext.due_date_raw if ext else None),
        ("supplier_name_printed", ext.supplier_name_printed if ext else None),
        ("supplier_registration_no", ext.supplier_registration_no if ext else None),
        ("printed_subtotal", ext.printed_subtotal if ext else None),
        ("printed_tax_amount", ext.printed_tax_amount if ext else None),
        ("printed_total_amount", ext.printed_total_amount if ext else None),
        ("model confidence", ext.confidence if ext else None),
        ("low_confidence_fields", ", ".join(ext.low_confidence_fields) if ext and ext.low_confidence_fields else None),
        ("model notes", ext.notes if ext else None),
    ]
    lines_html = ""
    if ext:
        line_rows = "".join(
            f"<tr><td>{html.escape(l.description)}</td><td>{l.quantity}</td><td>{l.unit or ''}</td>"
            f"<td>{l.unit_price}</td><td>{l.amount:,}</td><td>{l.tax_rate_percent}%</td></tr>"
            for l in ext.lines
        )
        lines_html = (
            "<table class='fields' style='margin-top:0.5rem;border-top:1px solid #eee;padding-top:4px'>"
            "<tr><td class='k'>description</td><td class='k'>qty</td><td class='k'>unit</td>"
            "<td class='k'>unit_price</td><td class='k'>amount</td><td class='k'>tax%</td></tr>"
            f"{line_rows}</table>"
        )
    field_html = "".join(
        f"<tr><td class='k'>{html.escape(k)}</td><td>{html.escape(str(v))}</td></tr>"
        for k, v in rows
        if v is not None
    )
    return f"<table class='fields'>{field_html}</table>{lines_html}"


def generate_review_queue_html(results: list[InvoiceResult], invoices_dir: Path, output_path: Path) -> None:
    flagged = [r for r in results if r.status in ("needs_review", "failed")]

    cards = []
    for r in flagged:
        try:
            img_bytes, mime = render_thumbnail(invoices_dir / r.file)
            img_b64 = base64.b64encode(img_bytes).decode("ascii")
            img_html = f"<img src='data:{mime};base64,{img_b64}' alt='{html.escape(r.file)}'>"
        except Exception:
            img_html = "<div>(could not render thumbnail)</div>"

        cards.append(f"""
        <div class="card">
          {img_html}
          <div class="fields">
            <span class="badge {r.status}">{r.status.upper()}</span>
            <div class="reason">{html.escape(r.reason)}</div>
            {_field_rows(r)}
            <div class="actions">Human reviewer action: verify/correct the fields above against the
              source image, then accept (register manually or re-run after fixing the source data) or reject.</div>
          </div>
        </div>""")

    registered = sum(1 for r in results if r.status == "registered")
    duplicate = sum(1 for r in results if r.status == "duplicate")

    html_doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Invoice Review Queue</title>
<style>{_STYLE}</style></head>
<body>
<h1>Invoice Review Queue</h1>
<div class="summary">
  {len(results)} invoices processed &middot; {registered} registered &middot; {duplicate} duplicate
  &middot; <strong>{len(flagged)} need attention</strong>
</div>
{"".join(cards) if cards else "<p>Nothing needs review - every invoice registered cleanly.</p>"}
</body></html>"""

    output_path.write_text(html_doc, encoding="utf-8")
