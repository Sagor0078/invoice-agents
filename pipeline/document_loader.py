import io
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium

from . import config


@dataclass
class LoadedDocument:
    mode: str  # "text" or "image"
    text: str | None = None
    # One entry per page that needs to go to the vision model, in order.
    images: list[tuple[bytes, str]] = field(default_factory=list)


def load_document(path: Path) -> LoadedDocument:
    suffix = path.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        return LoadedDocument(mode="image", images=[(path.read_bytes(), "image/jpeg")])
    if suffix == ".png":
        return LoadedDocument(mode="image", images=[(path.read_bytes(), "image/png")])
    if suffix == ".pdf":
        return _load_pdf(path)
    raise ValueError(f"Unsupported file type: {path}")


def _load_pdf(path: Path) -> LoadedDocument:
    pdf = pdfium.PdfDocument(str(path))
    try:
        page_texts = [page.get_textpage().get_text_range().strip() for page in pdf]
        total_chars = sum(len(t) for t in page_texts)

        if total_chars >= config.TEXT_LAYER_MIN_CHARS:
            if len(page_texts) == 1:
                return LoadedDocument(mode="text", text=page_texts[0])
            combined = "\n\n".join(f"--- page {i + 1} of {len(page_texts)} ---\n{t}" for i, t in enumerate(page_texts))
            return LoadedDocument(mode="text", text=combined)

        # No usable text layer (scanned/image-only PDF) -> rasterize every
        # page and treat them like photos, same as the JPG scans.
        images = []
        for page in pdf:
            bitmap = page.render(scale=200 / 72)
            buf = io.BytesIO()
            bitmap.to_pil().save(buf, format="PNG")
            images.append((buf.getvalue(), "image/png"))
        return LoadedDocument(mode="image", images=images)
    finally:
        pdf.close()


def render_thumbnail(path: Path) -> tuple[bytes, str]:
    """Returns (image_bytes, mime_type) for the review queue - always just
    the first page, regardless of how many pages the document extraction used."""
    suffix = path.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        return path.read_bytes(), "image/jpeg"
    if suffix == ".png":
        return path.read_bytes(), "image/png"
    if suffix == ".pdf":
        pdf = pdfium.PdfDocument(str(path))
        try:
            bitmap = pdf[0].render(scale=120 / 72)
            buf = io.BytesIO()
            bitmap.to_pil().save(buf, format="PNG")
            return buf.getvalue(), "image/png"
        finally:
            pdf.close()
    raise ValueError(f"Unsupported file type: {path}")
