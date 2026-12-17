import pytest

from docintel.extractors.base import ExtractorRegistry
from docintel.extractors.text import PlainTextExtractor


def test_registry_normalizes_extension() -> None:
    registry = ExtractorRegistry()
    registry.register(PlainTextExtractor())
    assert registry.resolve(".TXT") is not None


def test_registry_rejects_duplicate_extension() -> None:
    registry = ExtractorRegistry()
    registry.register(PlainTextExtractor())
    with pytest.raises(ValueError):
        registry.register(PlainTextExtractor())
