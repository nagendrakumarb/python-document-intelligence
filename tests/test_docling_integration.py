"""Real Docling integration coverage; this test does not mock the converter."""

from __future__ import annotations

import math
import struct
import zlib
from io import BytesIO
from pathlib import Path

import fitz
import pytest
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
    document.add_heading("Nested section", level=2)
    document.add_paragraph("Nested section content.")
    document.add_picture(BytesIO(_png_pixel()), width=Inches(0.25))
    document.add_paragraph("Figure 1: Embedded pixel image.", style="Caption")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Item"
    table.cell(0, 1).text = "Quantity"
    table.cell(1, 0).text = "Pencils"
    table.cell(1, 1).text = "12"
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
    assert any(block.text and "Nested section" in block.text for block in result.blocks)
    assert any(
        block.text and "Nested section content." in block.text
        for block in result.blocks
    )

    # The normalized sequence must preserve the order emitted by Docling.
    assert [block.sequence for block in result.blocks] == list(range(len(result.blocks)))
    text_positions = {
        marker: next(
            index for index, block in enumerate(result.blocks)
            if block.text and marker in block.text
        )
        for marker in (
            "Integration sample",
            "Real Docling integration content.",
            "Nested section",
            "Nested section content.",
            "Figure 1: Embedded pixel image.",
        )
    }
    assert list(text_positions.values()) == sorted(text_positions.values())
    assert all("hierarchy_level" in block.attributes for block in result.blocks)

    # Verify hierarchy relationships from real Docling items survive
    # normalization and resolve to the corresponding normalized blocks.
    blocks_by_id = {block.block_id: block for block in result.blocks}
    hierarchy_edges = [
        (block.block_id, child_id)
        for block in result.blocks
        for child_id in block.child_block_ids
        if child_id in blocks_by_id
    ]
    assert hierarchy_edges, "Real DOCX conversion should expose at least one mapped hierarchy edge"
    for parent_id, child_id in hierarchy_edges:
        assert blocks_by_id[child_id].parent_block_id == parent_id

    # This Docling DOCX pipeline does not currently emit page geometry.
    # Keep missing provenance missing; PDF geometry is covered separately below.
    assert all(
        block.source.bounding_box is None
        and block.source.coordinate_origin is None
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

    assert result.tables, "Docling should identify the embedded DOCX table"
    table_cells = result.tables[0]["cells"]
    assert table_cells, "The normalized table must retain individual cells"
    cell_text = [cell["text"] for cell in table_cells]
    assert {"Item", "Quantity", "Pencils", "12"}.issubset(set(cell_text))
    assert any(cell["is_column_header"] for cell in table_cells)
    assert any(cell["start_row"] == 1 for cell in table_cells)

    # DOCX conversion currently exposes this caption as a separate text
    # block, but Docling does not provide an explicit caption reference for
    # this fixture. Preserve the caption without inventing an association.
    assert all(
        not block.caption_block_ids for block in picture_blocks
    ), "The adapter must not infer a caption relationship from proximity"


@pytest.mark.parametrize(
    ("suffix", "sample", "expected"),
    [
        (".html", "<html><body><h1>HTML integration heading</h1><p>HTML body sample.</p></body></html>", "HTML body sample."),
        (".md", "# Markdown integration heading\n\nMarkdown body sample.", "Markdown body sample."),
    ],
)
def test_real_docling_converts_additional_text_formats(
    tmp_path: Path, suffix: str, sample: str, expected: str
):
    source = tmp_path / f"format-sample{suffix}"
    source.write_text(sample, encoding="utf-8")

    result = DoclingBackend().extract(source)

    assert result.engine == "docling"
    assert result.native_document is not None
    assert result.native_document.get("schema_name") == "DoclingDocument"
    assert result.blocks
    assert expected in result.full_text or any(
        block.text and expected in block.text for block in result.blocks
    )


def test_real_docling_preserves_csv_as_structured_table(tmp_path: Path):
    source = tmp_path / "table-sample.csv"
    source.write_text("Item,Quantity\nPencils,12\n", encoding="utf-8")

    result = DoclingBackend().extract(source)

    assert result.engine == "docling"
    assert result.native_document is not None
    assert result.native_document.get("schema_name") == "DoclingDocument"
    assert result.tables, "CSV rows should be exposed as a normalized table"
    cell_text = {
        cell.get("text")
        for table in result.tables
        for cell in table.get("cells", ())
    }
    assert {"Item", "Quantity", "Pencils", "12"}.issubset(cell_text)


def test_real_docling_pdf_preserves_page_and_coordinate_provenance(tmp_path: Path):
    source = tmp_path / "provenance-sample.pdf"
    pdf = fitz.open()
    page = pdf.new_page(width=612, height=792)
    page.insert_text((72, 100), "PDF provenance integration sample", fontsize=12)
    page.draw_rect(fitz.Rect(70, 80, 300, 120), color=(0, 0, 0))
    pdf.save(source)
    pdf.close()

    result = DoclingBackend().extract(source)

    matching_blocks = [
        block
        for block in result.blocks
        if block.text and "PDF provenance integration sample" in block.text
    ]
    assert matching_blocks, "Docling should extract the known PDF text"
    block = matching_blocks[0]
    assert block.source.page_number == 1
    assert block.source.bounding_box is not None
    assert len(block.source.bounding_box) == 4
    assert all(math.isfinite(value) for value in block.source.bounding_box)
    assert block.source.coordinate_origin is not None
    assert block.source.coordinate_space == "docling_page"



def _create_scanned_page_image(path: Path) -> None:
    """Render known text into pixels so no text layer remains in the image."""
    source = fitz.open()
    page = source.new_page(width=612, height=792)
    page.insert_text((72, 120), "Scanned image OCR integration sample", fontsize=28)
    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    pixmap.save(path)
    source.close()


def test_real_docling_extracts_text_from_standalone_image(tmp_path: Path):
    source = tmp_path / "scanned-image.png"
    _create_scanned_page_image(source)

    result = DoclingBackend().extract(source)

    assert result.engine == "docling"
    assert result.native_document is not None
    assert result.native_document.get("schema_name") == "DoclingDocument"
    assert "Scanned image OCR integration sample" in result.full_text
    assert result.blocks


def test_real_docling_extracts_text_from_image_only_scanned_pdf(tmp_path: Path):
    image_path = tmp_path / "scanned-page.png"
    _create_scanned_page_image(image_path)
    source = tmp_path / "image-only-scan.pdf"

    pdf = fitz.open()
    page = pdf.new_page(width=612, height=792)
    page.insert_image(page.rect, filename=str(image_path))
    pdf.save(source)
    pdf.close()

    result = DoclingBackend().extract(source)

    assert result.engine == "docling"
    assert result.native_document is not None
    assert "Scanned image OCR integration sample" in result.full_text
    matching_blocks = [
        block for block in result.blocks
        if block.text and "Scanned image OCR integration sample" in block.text
    ]
    assert matching_blocks
    assert matching_blocks[0].source.page_number == 1


class _PageRangeCaptureConverter:
    def __init__(self) -> None:
        self.options = None

    def convert(self, source: str, **options):
        self.options = options
        from types import SimpleNamespace

        return SimpleNamespace(document=None, errors=["fixture conversion stopped"])


def test_docling_extract_page_requests_only_the_selected_pdf_page(tmp_path: Path):
    source = tmp_path / "page-range.pdf"
    source.write_bytes(b"%PDF-fixture")
    converter = _PageRangeCaptureConverter()

    with pytest.raises(RuntimeError, match="fixture conversion stopped"):
        DoclingBackend(converter=converter).extract_page(source, 17)

    assert converter.options is not None
    assert converter.options["page_range"] == (17, 17)


@pytest.mark.parametrize("page_number", [0, -1])
def test_docling_extract_page_rejects_invalid_page_numbers(
    tmp_path: Path, page_number: int
):
    source = tmp_path / "page-range.pdf"
    source.write_bytes(b"%PDF-fixture")
    converter = _PageRangeCaptureConverter()

    with pytest.raises(ValueError, match="one-based positive integer"):
        DoclingBackend(converter=converter).extract_page(source, page_number)

    assert converter.options is None


def test_docling_rejects_page_ranges_for_non_pdf_sources(tmp_path: Path):
    source = tmp_path / "sample.docx"
    source.write_bytes(b"not-a-real-docx")
    converter = _PageRangeCaptureConverter()

    with pytest.raises(ValueError, match="PDF sources only"):
        DoclingBackend(converter=converter).extract(source, page_range=(1, 1))

    assert converter.options is None


def test_docling_advertises_only_the_declared_common_extensions():
    backend = DoclingBackend()
    assert {".pdf", ".docx", ".pptx", ".xlsx", ".html", ".md", ".csv", ".png", ".jpg"} <= set(
        backend.supported_extensions
    )
    assert ".bin" not in backend.supported_extensions


@pytest.mark.parametrize("source_kind", ["missing", "directory"])
def test_docling_reports_invalid_source_paths_before_conversion(tmp_path: Path, source_kind: str):
    source = tmp_path / "not-a-document"
    if source_kind == "directory":
        source.mkdir()
        expected_error = IsADirectoryError
    else:
        expected_error = FileNotFoundError

    with pytest.raises(expected_error):
        DoclingBackend().extract(source)


def test_mixed_visual_and_text_context_keeps_ocr_inside_its_picture_block(
    tmp_path: Path,
):
    """OCR text stays attached to its visual; surrounding prose/caption stay ordered."""
    from docintel.models import TextObservation
    from docintel.ocr import OCRManager

    source = tmp_path / "mixed-context.docx"
    _create_docx_with_picture(source)
    result = DoclingBackend().extract(source)

    picture_block = next(
        block for block in result.blocks
        if block.kind == "image" and block.asset_id
    )
    caption_block = next(
        block for block in result.blocks
        if block.text and "Figure 1: Embedded pixel image." in block.text
    )
    surrounding_text = [
        block for block in result.blocks
        if block.text and (
            "Real Docling integration content." in block.text
            or "Figure 1: Embedded pixel image." in block.text
        )
    ]

    observation = TextObservation(
        text="DIAGRAM LABEL",
        engine="fixture",
        confidence=1.0,
        bounding_box=(1.0, 2.0, 20.0, 12.0),
    )
    enriched = OCRManager().attach_observations(picture_block, (observation,))

    assert enriched.text_observations == (observation,)
    assert enriched.asset_id == picture_block.asset_id
    assert enriched.source == picture_block.source
    assert enriched.sequence == picture_block.sequence
    assert enriched.kind == "image"
    assert enriched.text is None
    assert caption_block.block_id != enriched.block_id
    assert caption_block.text_observations == ()
    assert surrounding_text
    assert [block.sequence for block in surrounding_text] == sorted(
        block.sequence for block in surrounding_text
    )
    assert picture_block.text_observations == ()



def test_real_docling_extract_page_converts_only_the_requested_pdf_page(tmp_path: Path):
    source = tmp_path / "three-page-range.pdf"
    pdf = fitz.open()
    for page_number in range(1, 4):
        page = pdf.new_page(width=612, height=792)
        page.insert_text((72, 100), f"Page marker {page_number}", fontsize=14)
    pdf.save(source)
    pdf.close()

    result = DoclingBackend().extract_page(source, 2)

    assert "Page marker 2" in result.full_text
    assert "Page marker 1" not in result.full_text
    assert "Page marker 3" not in result.full_text
    matching = [
        block for block in result.blocks
        if block.text and "Page marker 2" in block.text
    ]
    assert matching
    assert matching[0].source.page_number == 2
