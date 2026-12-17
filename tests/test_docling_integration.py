"""Real Docling integration coverage; this test does not mock the converter."""

from __future__ import annotations

import struct
import zlib
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.shared import Inches

from docintel.docling_backend import DoclingBackend


def _png_pixel() -> bytes:
    """Build a valid 1x1 RGB PNG using only the Python standard library."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + chunk(b"IEND", b"")
    )


def _create_docx_with_picture(path: Path) -> None:
    """Create a standards-compliant DOCX with text and a real embedded PNG."""
    document = Document()
    document.add_heading("Integration sample", level=1)
    document.add_paragraph("Real Docling integration content.")
    document.add_picture(BytesIO(_png_pixel()), width=Inches(0.25))
    document.add_paragraph("Figure 1: Embedded pixel image.", style="Caption")
    document.save(path)


def test_real_docling_converts_docx_and_exports_native_document(tmp_path: Path):
    source = tmp_path / "integration-sample.docx"
    _create_docx_with_picture(source)

    result = DoclingBackend().extract(source)

    assert result.engine == "docling"
    assert "Real Docling integration content." in result.full_text
    assert result.native_document is not None
    assert result.native_document.get("schema_name") == "DoclingDocument"
    assert result.blocks
    assert any(
        block.text and "Real Docling integration content." in block.text
        for block in result.blocks
    )
    assert result.images, "Docling should identify the embedded DOCX picture"
    picture_assets = [asset for asset in result.images if asset.get("data_base64")]
    assert picture_assets, "The embedded picture must be exported as actual image bytes"
    picture_asset_ids = {asset["id"] for asset in picture_assets}
    picture_blocks = [
        block for block in result.blocks if block.asset_id in picture_asset_ids
    ]
    assert picture_blocks, "The picture block must reference its extracted asset"

    caption_blocks = [
        block
        for block in result.blocks
        if block.text and "Figure 1: Embedded pixel image." in block.text
    ]
    assert caption_blocks, "The figure caption must remain a distinct text block"

    # Only preserve relationships Docling actually identifies. Do not infer a
    # caption link from nearby text or document order.
    native_caption_ids = {
        reference
        for block in picture_blocks
        for reference in block.caption_block_ids
    }
    assert native_caption_ids, "Docling should identify the picture's caption"
    caption_block_ids = {block.block_id for block in caption_blocks}
    assert native_caption_ids & caption_block_ids, (
        "The normalized picture-caption relationship must resolve to the "
        "caption's normalized content block"
    )
