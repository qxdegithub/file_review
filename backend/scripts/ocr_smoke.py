from __future__ import annotations

import io
from pathlib import Path

from file_review.parsing import parse_document
from PIL import Image, ImageDraw, ImageFont


def _font(size: int = 64) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "DejaVuSans.ttf",
    )
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _invoice_image() -> bytes:
    image = Image.new("RGB", (1400, 280), "white")
    draw = ImageDraw.Draw(image)
    draw.text((55, 90), "INVOICE 12345", fill="black", font=_font())
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def main() -> None:
    image_bytes = _invoice_image()
    image_doc = parse_document("invoice.png", image_bytes)
    normalized = " ".join(image_doc.units[0]["text"].upper().split())
    assert "INVOICE" in normalized, f"image OCR missed INVOICE: {normalized!r}"
    assert "12345" in normalized, f"image OCR missed 12345: {normalized!r}"
    assert image_doc.metadata["ocr"] is True

    image = Image.open(io.BytesIO(image_bytes))
    pdf_buffer = io.BytesIO()
    image.save(pdf_buffer, format="PDF", resolution=150.0)
    pdf_doc = parse_document("invoice.pdf", pdf_buffer.getvalue())
    pdf_text = " ".join(pdf_doc.markdown.upper().split())
    assert "INVOICE" in pdf_text, f"PDF OCR missed INVOICE: {pdf_text!r}"
    assert "12345" in pdf_text, f"PDF OCR missed 12345: {pdf_text!r}"
    assert any("OCR" in warning for warning in pdf_doc.warnings)

    print(
        "real OCR smoke passed:",
        {
            "image_text": normalized,
            "pdf_pages": pdf_doc.metadata["pages"],
            "pdf_warnings": pdf_doc.warnings,
            "tesseract_font": Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf").exists(),
        },
    )


if __name__ == "__main__":
    main()
