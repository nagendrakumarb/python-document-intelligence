"""Real Docling integration coverage; this test does not mock the converter."""

from __future__ import annotations

import base64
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
        "word/_rels/document.xml.rels": """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdImage1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/pixel.png"/>
</Relationships>""",
        "word/media/pixel.png": base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/"
            "l9sAAAAASUVORK5CYII="
        ),
        "word/document.xml": """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
 xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
  <w:body>
    <w:p>
      <w:r><w:t>Real Docling integration content.</w:t></w:r>
      <w:r><w:drawing><wp:inline><wp:extent cx="9525" cy="9525"/>
        <wp:docPr id="1" name="Embedded test picture"/>
        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
          <pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="pixel.png"/><pic:cNvPicPr/></pic:nvPicPr>
            <pic:blipFill><a:blip r:embed="rIdImage1"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
            <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="9525" cy="9525"/></a:xfrm>
              <a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
          </pic:pic>
        </a:graphicData></a:graphic>
      </wp:inline></w:drawing></w:r>
    </w:p>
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
    assert result.images, "Docling should identify the embedded DOCX picture"
    picture_assets = [asset for asset in result.images if asset.get("data_base64")]
    assert picture_assets, "The embedded picture must be exported as actual image bytes"
    picture_asset_ids = {asset["id"] for asset in picture_assets}
    assert any(block.asset_id in picture_asset_ids for block in result.blocks)
