from dataclasses import dataclass, field


@dataclass
class LineItem:
    description: str
    quantity: int | None
    unit: str | None
    unit_price: int | None
    amount: int
    tax_rate_percent: int | None
    tax_code: str | None = None  # filled in by normalize.py


@dataclass
class ExtractedInvoice:
    invoice_number: str
    issue_date_raw: str
    due_date_raw: str
    supplier_name_printed: str
    supplier_registration_no: str | None
    lines: list[LineItem]
    printed_subtotal: int | None
    printed_tax_amount: int | None
    printed_total_amount: int | None
    confidence: float
    low_confidence_fields: list[str]
    notes: str
    raw_model_json: dict = field(default_factory=dict)


@dataclass
class InvoiceResult:
    file: str
    status: str  # "registered" | "duplicate" | "needs_review" | "failed"
    reason: str
    accounting_id: str | None = None
    partner_code: str | None = None
    partner_name: str | None = None
    invoice_number: str | None = None
    issue_date: str | None = None
    due_date: str | None = None
    subtotal: int | None = None
    tax_amount: int | None = None
    total_amount: int | None = None
    extraction: ExtractedInvoice | None = None
    extra: dict = field(default_factory=dict)
