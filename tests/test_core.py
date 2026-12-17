from pathlib import Path

import pytest

from docintel.core import DocumentIntelligence, LegacyExtractorBackend
from docintel.docling_backend import DoclingBackend
from docintel.errors import UnsupportedFormatError


def test_default_backend_is_docling():
    assert isinstance(DocumentIntelligence().backend, DoclingBackend)


def test_legacy_backend_extracts_utf8_text(tmp_path: Path) -> None:
    source = tmp_path / "sample.txt"
    source.write_text("Hello, document intelligence!\nSecond line.", encoding="utf-8")

    result = DocumentIntelligence(backend=LegacyExtractorBackend()).extract(source)

    assert result.content_type == "text"
    assert result.full_text == "Hello, document intelligence!\nSecond line."
    assert result.metadata.filename == "sample.txt"
    assert result.engine == "plain-text"


def test_reports_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        DocumentIntelligence(backend=LegacyExtractorBackend()).extract(tmp_path / "missing.txt")


def test_rejects_unsupported_legacy_format(tmp_path: Path) -> None:
    source = tmp_path / "sample.bin"
    source.write_bytes(b"binary")

    with pytest.raises(UnsupportedFormatError):
        DocumentIntelligence(backend=LegacyExtractorBackend()).extract(source)


def test_default_backend_advertises_common_docling_formats():
    supported = DocumentIntelligence().supported_extensions
    assert {".pdf", ".docx", ".pptx", ".xlsx", ".png"}.issubset(set(supported))
