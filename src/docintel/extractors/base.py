"""Extractor protocol and registry."""

from typing import Protocol

from docintel.models import ExtractionResult


class Extractor(Protocol):
    """Contract implemented by each format-specific extraction engine."""

    name: str
    extensions: tuple[str, ...]

    def extract(self, source_path: str) -> ExtractionResult: ...


class ExtractorRegistry:
    """Resolve a single extractor by a source file's extension."""

    def __init__(self) -> None:
        self._extractors: dict[str, Extractor] = {}

    def register(self, extractor: Extractor) -> None:
        for extension in extractor.extensions:
            normalized = extension.lower()
            if not normalized.startswith("."):
                raise ValueError(f"Extensions must start with a dot: {extension!r}")
            if normalized in self._extractors:
                raise ValueError(f"An extractor is already registered for {normalized}")
            self._extractors[normalized] = extractor

    def resolve(self, extension: str) -> Extractor | None:
        return self._extractors.get(extension.lower())

    @property
    def supported_extensions(self) -> tuple[str, ...]:
        return tuple(sorted(self._extractors))
