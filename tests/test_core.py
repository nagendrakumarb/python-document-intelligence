from pathlib import Path

import pytest

from docintel.core import DocumentIntelligence
from docintel.errors import UnsupportedFormatError


def test_extracts_utf8_text(tmp_path: Path) -> None:
    source = tmp_path / "sample.txt"
    source.write_text("Hello, document intelligence!\nSecond line.", encoding="utf-8")

    result = DocumentIntelligence().extract(source)

    assert result.content_type == "text"
    assert result.full_text == "Hello, document intelligence!\nSecond line."
    assert result.metadata.filename == "sample.txt"
    assert result.engine == "plain-text"


def test_reports_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        DocumentIntelligence().extract(tmp_path / "missing.txt")


def test_rejects_unsupported_format(tmp_path: Path) -> None:
    source = tmp_path / "sample.bin"
    source.write_bytes(b"binary")

    with pytest.raises(UnsupportedFormatError):
        DocumentIntelligence().extract(source)


def test_lists_supported_extensions() -> None:
    assert ".txt" in DocumentIntelligence().supported_extensions
