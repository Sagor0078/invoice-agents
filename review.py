"""Review-queue state: reads/updates output/summary.json (written by main.py)
and pairs each flagged invoice with its cached extraction for display/editing.
"""
import html
import json
from pathlib import Path

from pipeline import config
from pipeline.normalize import RATE_PERCENT_TO_CODE, normalize_date
from pipeline.partner_match import match_partner

SUMMARY_PATH = config.OUTPUT_DIR / "summary.json"
FLAGGED_STATUSES = ("needs_review", "failed")


def _load_summary() -> dict:
    if not SUMMARY_PATH.exists():
        return {"results": [], "usage_totals": {}}
    return json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))


def _save_summary(data: dict) -> None:
    SUMMARY_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get_extraction(file_name: str) -> dict | None:
    stem = Path(file_name).stem
    matches = sorted(config.CACHE_DIR.glob(f"{stem}-*.json"))
    if not matches:
        return None
    return json.loads(matches[-1].read_text(encoding="utf-8"))["extracted"]


def queue_items() -> list[dict]:
    """Currently-flagged invoices, each with its cached extraction if one exists."""
    data = _load_summary()
    items = []
    for r in data["results"]:
        if r["status"] in FLAGGED_STATUSES:
            items.append({"result": r, "extraction": get_extraction(r["file"])})
    return items


def get_result(file_name: str) -> dict | None:
    for r in _load_summary()["results"]:
        if r["file"] == file_name:
            return r
    return None


def update_result(file_name: str, **fields) -> None:
    data = _load_summary()
    for r in data["results"]:
        if r["file"] == file_name:
            r.update(fields)
            break
    _save_summary(data)


def lines_payload(extraction: dict) -> list[dict]:
    return [
        {
            "description": l["description"],
            "quantity": l.get("quantity"),
            "unit": l.get("unit") or "式",
            "unit_price": l.get("unit_price"),
            "amount": l["amount"],
            "tax_code": RATE_PERCENT_TO_CODE.get(l.get("tax_rate_percent")),
        }
        for l in extraction["lines"]
    ]


_STYLE = """
body { font-family: -apple-system, Helvetica, Arial, sans-serif; margin: 2rem; background: #f7f7f8; color: #1a1a1a; }
h1 { font-size: 1.4rem; }
.summary { margin-bottom: 1.5rem; color: #444; }
.banner { padding: 0.7rem 1rem; border-radius: 6px; margin-bottom: 1.5rem; font-size: 0.9rem; }
.banner.ok { background: #e5f3e8; border: 1px solid #2f6f4e; color: #1e4a33; }
.banner.err { background: #fbe9e7; border: 1px solid #b23e1d; color: #7a2a13; }
.card { display: flex; gap: 1.5rem; background: white; border: 1px solid #ddd; border-radius: 8px;
        padding: 1rem; margin-bottom: 1.5rem; }
.card img { max-width: 320px; border: 1px solid #ccc; align-self: flex-start; }
.card .fields { flex: 1; }
.badge { display: inline-block; padding: 0.15rem 0.6rem; border-radius: 12px; font-size: 0.8rem;
         font-weight: 600; color: white; background: #b8860b; }
.reason { background: #fff4e5; border-left: 3px solid #b8860b; padding: 0.5rem 0.8rem; margin: 0.5rem 0 1rem; font-size: 0.88rem; }
table.lines { border-collapse: collapse; font-size: 0.85rem; margin: 0.6rem 0 1rem; color: #444; }
table.lines td { padding: 2px 8px 2px 0; }
.form-grid { display: grid; grid-template-columns: auto 1fr auto 1fr; gap: 0.5rem 0.8rem; align-items: center; margin-bottom: 1rem; }
.form-grid label { font-size: 0.82rem; color: #555; text-align: right; }
.form-grid input, .form-grid select { padding: 0.3rem 0.4rem; font-size: 0.9rem; border: 1px solid #ccc; border-radius: 4px; }
.actions { display: flex; gap: 0.6rem; }
button { padding: 0.45rem 1rem; border-radius: 5px; border: none; font-size: 0.88rem; cursor: pointer; }
button.register { background: #2f6f4e; color: white; }
button.reject { background: #b23e1d; color: white; }
"""


def render_review_page(items: list[dict], partners: list[dict], message: str | None, ok: bool) -> str:
    banner = ""
    if message:
        banner = f"<div class='banner {'ok' if ok else 'err'}'>{html.escape(message)}</div>"

    if not items:
        body = "<p>Nothing needs review right now — run <code>make run</code> to process invoices.</p>"
    else:
        cards = []
        for item in items:
            r, ext = item["result"], item["extraction"]
            file_name = r["file"]

            if ext:
                match = match_partner(ext.get("supplier_name_printed", ""), ext.get("supplier_registration_no"), partners)
                best_guess = match.partner_code
                issue_date = normalize_date(ext.get("issue_date", "")) or ext.get("issue_date", "")
                due_date = normalize_date(ext.get("due_date", "")) or ext.get("due_date", "")
                invoice_number = ext.get("invoice_number", "")
                line_rows = "".join(
                    f"<tr><td>{html.escape(l['description'])}</td><td>qty {l.get('quantity')}</td>"
                    f"<td>{html.escape(l.get('unit') or '')}</td><td>¥{l['amount']:,}</td>"
                    f"<td>{l.get('tax_rate_percent')}%</td></tr>"
                    for l in ext["lines"]
                )
            else:
                match = None
                best_guess = None
                issue_date = due_date = invoice_number = ""
                line_rows = "<tr><td>(no cached extraction found for this file)</td></tr>"

            partner_options = "".join(
                f"<option value='{p['partner_code']}' {'selected' if p['partner_code'] == best_guess else ''}>"
                f"{html.escape(p['name'])} ({p['partner_code']})</option>"
                for p in partners
            )
            partner_options = "<option value=''>-- select supplier --</option>" + partner_options

            cards.append(f"""
        <div class="card">
          <img src="/review/image/{file_name}" alt="{html.escape(file_name)}">
          <div class="fields">
            <span class="badge">{r['status'].upper()}</span> <strong>{html.escape(file_name)}</strong>
            <div class="reason">{html.escape(r['reason'])}</div>
            <table class="lines">{line_rows}</table>
            <form method="post" action="/review/{file_name}/register">
              <div class="form-grid">
                <label>Supplier</label>
                <select name="partner_code" required>{partner_options}</select>
                <label>Invoice #</label>
                <input name="invoice_number" value="{html.escape(invoice_number)}" required>
                <label>Issue date</label>
                <input name="issue_date" value="{html.escape(issue_date)}" placeholder="YYYY-MM-DD" required>
                <label>Due date</label>
                <input name="due_date" value="{html.escape(due_date)}" placeholder="YYYY-MM-DD" required>
                <label>Subtotal</label>
                <input name="subtotal" type="number" value="{r.get('subtotal') if r.get('subtotal') is not None else ''}" required>
                <label>Tax</label>
                <input name="tax_amount" type="number" value="{r.get('tax_amount') if r.get('tax_amount') is not None else ''}" required>
                <label>Total</label>
                <input name="total_amount" type="number" value="{r.get('total_amount') if r.get('total_amount') is not None else ''}" required>
              </div>
              <div class="actions">
                <button class="register" type="submit">Register</button>
                <button class="reject" type="submit" formaction="/review/{file_name}/reject" formnovalidate>Reject</button>
              </div>
            </form>
          </div>
        </div>""")
        body = "".join(cards)

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Invoice Review</title>
<style>{_STYLE}</style></head>
<body>
<h1>Invoice Review Queue</h1>
<div class="summary">{len(items)} invoice(s) need attention. Line items shown here are read-only —
correct the header fields (supplier, dates, totals) and Register, or Reject to leave it out.</div>
{banner}
{body}
</body></html>"""
