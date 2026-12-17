"""Real Docling integration coverage for PowerPoint and Excel workbooks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("openpyxl", reason="Install the optional office dependencies to run XLSX tests")
pytest.importorskip("pptx", reason="Install the optional office dependencies to run PPTX tests")

from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches

from docintel.docling_backend import DoclingBackend


def test_real_docling_converts_pptx_and_preserves_slide_text(tmp_path: Path):
    source = tmp_path / "presentation-sample.pptx"
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    title = slide.shapes.title
    if title is not None:
        title.text = "Quarterly Overview"
    textbox = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(5), Inches(1))
    textbox.text_frame.text = "Revenue increased during the quarter."
    presentation.save(source)

    result = DoclingBackend().extract(source)

    assert result.engine == "docling"
    assert result.native_document is not None
    assert result.native_document.get("schema_name") == "DoclingDocument"
    native_text = json.dumps(result.native_document, ensure_ascii=False)
    assert "Quarterly Overview" in native_text
    assert "Revenue increased during the quarter." in native_text
    assert result.blocks


def test_real_docling_converts_xlsx_and_preserves_cell_values(tmp_path: Path):
    source = tmp_path / "workbook-sample.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Inventory"
    sheet.append(["Item", "Quantity"])
    sheet.append(["Markers", 24])
    workbook.save(source)

    result = DoclingBackend().extract(source)

    assert result.engine == "docling"
    assert result.native_document is not None
    assert result.native_document.get("schema_name") == "DoclingDocument"
    native_text = json.dumps(result.native_document, ensure_ascii=False)
    assert "Inventory" in native_text
    assert "Markers" in native_text
    assert "Quantity" in native_text
    assert result.blocks or result.tables
