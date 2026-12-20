"""Real EasyOCR integration on visual content embedded in a mixed DOCX."""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.shared import Inches
from PIL import Image, ImageDraw, ImageFont

from docintel.docling_backend import DoclingBackend
from docintel.ocr import EasyOCREngine, OCRManager


def _make_labeled_image() -> bytes:
    image = Image.new("RGB", (1200, 260), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("DejaVuSans.ttf", 82)
    draw.text((35, 65), "DIAGRAM LABEL 4827", fill="black", font=font)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_real_easyocr_attaches_image_text_without_flattening_docx_context(
    tmp_path: Path,
) -> None:
    source = tmp_path / "mixed-visual-text.docx"
    document = Document()
    document.add_paragraph("Context before the diagram remains ordinary document text.")
    document.add_picture(BytesIO(_make_labeled_image()), width=Inches(5.5))
    document.add_paragraph("Context after the diagram remains ordinary document text.")
    document.save(source)

    extracted = DoclingBackend().extract(source)
    picture_block = next(
        block for block in extracted.blocks if block.kind == "image" and block.asset_id
    )
    asset = next(
        item for item in extracted.images
        if item["id"] == picture_block.asset_id and item.get("data_base64")
    )
    image_path = tmp_path / "extracted-picture.png"
    image_path.write_bytes(base64.b64decode(asset["data_base64"]))

    enriched, result = OCRManager(EasyOCREngine(languages=("en",))).recognize_block(
        picture_block, image_path
    )

    recognized = " ".join(item.text for item in result.observations).upper()
    assert "DIAGRAM" in recognized
    assert "LABEL" in recognized
    assert "4827" in recognized
    assert enriched.text_observations == result.observations
    assert enriched.asset_id == picture_block.asset_id
    assert enriched.source == picture_block.source
    assert enriched.kind == "image"
    assert enriched.text is None
    assert picture_block.text_observations == ()

    before = next(
        block for block in extracted.blocks
        if block.text and "Context before the diagram" in block.text
    )
    after = next(
        block for block in extracted.blocks
        if block.text and "Context after the diagram" in block.text
    )
    assert before.sequence < enriched.sequence < after.sequence
    assert before.text_observations == ()
    assert after.text_observations == ()
