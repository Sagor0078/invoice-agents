import math
import re

from .models import ExtractedInvoice, LineItem

TAX_RATES = {"T10": 0.10, "T08": 0.08}
RATE_PERCENT_TO_CODE = {10: "T10", 8: "T08"}

_ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_SLASH_DATE = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$")
_JP_DATE = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日$")


def normalize_date(raw: str) -> str | None:
    """Best-effort normalization to YYYY-MM-DD. Returns None if unparsable."""
    raw = raw.strip()
    for pattern in (_ISO_DATE, _SLASH_DATE, _JP_DATE):
        m = pattern.match(raw)
        if m:
            year, month, day = (int(x) for x in m.groups())
            return f"{year:04d}-{month:02d}-{day:02d}"
    return None


class NormalizationIssue(Exception):
    """Raised when the extracted data can't be safely turned into an API payload."""


def assign_tax_codes(lines: list[LineItem]) -> list[str]:
    """Mutates each line's tax_code in place. Returns a list of problem descriptions
    for any line whose printed tax rate doesn't map to a known API tax code."""
    problems = []
    for i, line in enumerate(lines):
        code = RATE_PERCENT_TO_CODE.get(line.tax_rate_percent)
        if code is None:
            problems.append(
                f"lines[{i}] ({line.description!r}): unrecognized tax rate "
                f"{line.tax_rate_percent!r}% - only 10% and 8% map to a known tax code"
            )
        line.tax_code = code
    return problems


def recompute_amounts(lines: list[LineItem]) -> tuple[int, int, int, dict]:
    """Recomputes subtotal/tax/total from line items using the exact same
    per-tax-code floor arithmetic as accounting_api.py's _check_business_rules."""
    subtotal = sum(line.amount for line in lines)

    subtotal_by_code: dict[str, int] = {}
    for line in lines:
        subtotal_by_code[line.tax_code] = subtotal_by_code.get(line.tax_code, 0) + line.amount

    tax_by_code = {code: math.floor(amt * TAX_RATES[code]) for code, amt in subtotal_by_code.items()}
    tax_amount = sum(tax_by_code.values())
    total = subtotal + tax_amount
    return subtotal, tax_amount, total, tax_by_code


def verify_against_printed(extracted: ExtractedInvoice, recomputed_total: int) -> str | None:
    """Compares our recomputed total to the total printed on the source document.
    Returns a human-readable mismatch reason, or None if they agree (or nothing
    was printed to compare against)."""
    if extracted.printed_total_amount is None:
        return None
    if recomputed_total != extracted.printed_total_amount:
        return (
            f"recomputed total from line items ({recomputed_total:,}) does not match "
            f"the total printed on the document ({extracted.printed_total_amount:,}) - "
            f"likely a missed, merged, or misread line item"
        )
    return None
