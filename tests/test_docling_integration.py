"""Real Docling integration coverage; this test does not mock the converter."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from docintel.docling_backend import DoclingBackend


def _create_minimal_docx(path: Path) -> None:
    """Create a valid minimal DOCX without adding a test-only authoring dependency."""
    entries = {
        "[Content_Types].xml": """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>""",
        "_rels/.rels": """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""",
        "word/document.xml": """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>Real Docling integration content.</w:t></w:r></w:p>
    <w:sectPr/>
  </w:body>
</w:document>""",
    }
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)


def test_real_docling_converts_docx_and_exports_native_document(tmp_path: Path):
    source = tmp_path / "integration-sample.docx"
    _create_minimal_docx(source)

    result = DoclingBackend().extract(source)

    assert result.engine == "docling"
    assert "Real Docling integration content." in result.full_text
    assert result.native_document is not None
    assert result.native_document.get("schema_name") == "DoclingDocument"
    assert result.blocks
    assert any(block.text and "Real Docling integration content." in block.text
               for block in result.blocks)
