import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

ACCOUNTING_API_BASE = os.environ.get("ACCOUNTING_API_BASE", "http://localhost:8080")
ACCOUNTING_API_KEY = os.environ.get("ACCOUNTING_API_KEY", "demo-key-1234")

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"

INVOICES_DIR = ROOT / "invoices"
CACHE_DIR = ROOT / ".cache" / "extractions"
OUTPUT_DIR = ROOT / "output"

# A PDF page is treated as having a usable text layer once it clears this
# many extracted characters; short/empty text (image-only PDFs) falls back
# to rasterize-and-send-to-vision instead.
TEXT_LAYER_MIN_CHARS = 40

# Below this self-reported extraction confidence, an invoice is routed to
# human review instead of being auto-registered.
CONFIDENCE_REVIEW_THRESHOLD = 0.75

# Below this partner-name match score (0-1, see pipeline/partner_match.py),
# a supplier match is not considered confident enough to auto-register.
PARTNER_MATCH_THRESHOLD = 0.72

CACHE_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
