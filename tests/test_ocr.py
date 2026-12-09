from __future__ import annotations

import shutil
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.knowledge import extract_text

pytestmark = pytest.mark.skipif(
    shutil.which("tesseract") is None, reason="Tesseract is not installed."
)

_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def scanned_pdf(*pages: str) -> bytes:
    import pymupdf
    from PIL import Image, ImageDraw, ImageFont

    document = pymupdf.open()
    for text in pages:
        image = Image.new("RGB", (1200, 400), "white")
        draw = ImageDraw.Draw(image)
        try:
            font = ImageFont.truetype(_FONT, 140)
        except OSError:
            font = ImageFont.load_default(size=140)
        draw.text((60, 100), text, fill="black", font=font)
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        page = document.new_page(width=612, height=792)
        page.insert_image(pymupdf.Rect(40, 40, 572, 300), stream=buffer.getvalue())
    data = document.tobytes()
    document.close()
    return data


def test_scanned_pdf_is_read_with_ocr() -> None:
    settings = Settings(_env_file=None, joseph_ocr_enabled=True, joseph_ocr_max_pages=2)
    text = extract_text("scan.pdf", scanned_pdf("ORION"), settings)
    assert "ORION" in text.upper()


def test_ocr_stops_at_the_page_limit() -> None:
    settings = Settings(_env_file=None, joseph_ocr_enabled=True, joseph_ocr_max_pages=1)
    text = extract_text("scan.pdf", scanned_pdf("ORION", "SECOND"), settings)
    assert "ORION" in text.upper()
    assert "SECOND" not in text.upper()


def test_ocr_can_be_disabled() -> None:
    settings = Settings(_env_file=None, joseph_ocr_enabled=False)
    with pytest.raises(ValueError, match="OCR"):
        extract_text("scan.pdf", scanned_pdf("ORION"), settings)


def test_upload_uses_ocr(client: TestClient) -> None:
    response = client.post(
        "/api/documents/upload",
        files={
            "file": ("scan.pdf", scanned_pdf("ORION"), "application/pdf"),
        },
    )
    assert response.status_code == 201
    assert response.json()["chunk_count"] == 1
