import base64
from pathlib import Path

import fitz
from openpyxl import Workbook
from PIL import Image

from docintel.core import DocumentIntelligence, LegacyExtractorBackend


def _legacy_service() -> DocumentIntelligence:
    return DocumentIntelligence(backend=LegacyExtractorBackend())


def test_extracts_pdf_text(tmp_path: Path) -> None:
    source = tmp_path / "sample.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "PDF extraction works")
    document.save(source)
    document.close()

    result = _legacy_service().extract(source)

    assert result.content_type == "pdf"
    assert "PDF extraction works" in result.full_text
    assert result.text[0].page_number == 1
    assert result.engine == "pymupdf"
    assert len(result.blocks) == 1
    assert result.blocks[0].kind == "text"
    assert result.blocks[0].source.page_number == 1


def test_extracts_excel_sheets_and_values(tmp_path: Path) -> None:
    source = tmp_path / "sample.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Questions"
    sheet.append(["Question", "Answer"])
    sheet.append(["What is 2 + 2?", 4])
    workbook.save(source)
    workbook.close()

    result = _legacy_service().extract(source)

    assert result.content_type == "spreadsheet"
    assert result.tables[0]["sheet_name"] == "Questions"
    assert result.tables[0]["rows"][1] == ["What is 2 + 2?", 4]
    assert "What is 2 + 2?" in result.full_text
    assert result.text[0].source_region == "A1:B2"
    assert len(result.blocks) == 1
    assert result.blocks[0].kind == "table"
    assert result.blocks[0].source.sheet_name == "Questions"
    assert result.blocks[0].source.source_region == "A1:B2"


def test_extracts_image_metadata_and_preserves_original_bytes(tmp_path: Path) -> None:
    source = tmp_path / "sample.png"
    Image.new("RGB", (12, 8), "white").save(source)

    result = _legacy_service().extract(source)

    image = result.images[0]
    assert result.content_type == "image"
    assert image["width"] == 12
    assert image["height"] == 8
    assert base64.b64decode(str(image["data_base64"])) == source.read_bytes()
    assert len(result.blocks) == 1
    assert result.blocks[0].kind == "image"
    assert result.blocks[0].asset_id == image["asset_id"]
    assert result.blocks[0].source.bounding_box == (0.0, 0.0, 12.0, 8.0)


def test_legacy_backend_registers_its_supported_formats() -> None:
    supported = _legacy_service().supported_extensions
    assert {".pdf", ".xlsx", ".png", ".txt"}.issubset(set(supported))



def test_csv_questions_are_preserved_as_structured_rows(tmp_path: Path) -> None:
    source = tmp_path / "questions.csv"
    source.write_text(
        "No,Topic,Question,Option A,Option B,Option C,Option D,Correct Answer,Explanation\\n"
        '1,Cloud,What is LUIS?,Entity,Intent,Phrase list,QnA,B. Intent,Example explanation\\n'
        '2,Security,Which deployment is on-premises?,Private endpoint,Containers,VM,Storage,B. Containers,Second explanation\\n',
        encoding="utf-8",
    )

    result = _legacy_service().extract(source)

    assert result.content_type == "spreadsheet"
    assert len(result.blocks) == 2
    assert result.blocks[0].attributes["headers"][2] == "Question"
    assert result.blocks[0].attributes["rows"][0][3:7] == [
        "Entity", "Intent", "Phrase list", "QnA",
    ]
    assert result.blocks[1].attributes["rows"][0][2] == "Which deployment is on-premises?"
