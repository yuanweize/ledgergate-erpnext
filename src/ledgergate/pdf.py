"""Render a visible DRAFT / NOT A TAX INVOICE overlay on every draft page."""

from io import BytesIO

from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas


def draft_watermark(data: bytes) -> bytes:
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("Encrypted PDF cannot be watermarked")
    writer = PdfWriter()
    for source_page in reader.pages:
        page = writer.add_page(source_page)
        # Normalize rotated pages before placing the overlay.
        if page.rotation:
            page.transfer_rotation_to_content()
        w = float(page.mediabox.width)
        h = float(page.mediabox.height)
        if w <= 0 or h <= 0 or w > 14400 or h > 14400:
            raise ValueError("Unsupported PDF page dimensions")
        overlay = BytesIO()
        c = Canvas(overlay, pagesize=(w, h))
        c.saveState()
        c.translate(w / 2, h / 2)
        c.rotate(38)
        c.setFillColorRGB(0.58, 0.12, 0.12)
        c.setFillAlpha(0.22)
        c.setFont("Helvetica-Bold", max(12, min(48, w / 14)))
        c.drawCentredString(0, 0, "DRAFT — NOT A TAX INVOICE")
        c.restoreState()
        c.showPage()
        c.save()
        page.merge_page(PdfReader(overlay).pages[0])
    result = BytesIO()
    writer.write(result)
    return result.getvalue()
