"""Application service: the single processing entrypoint for all adapters."""

from pathlib import Path
from typing import Protocol

from docintel.docling_backend import DoclingBackend
from docintel.errors import UnsupportedFormatError
from docintel.extractors.base import ExtractorRegistry
from docintel.extractors.csv import CsvExtractor
from docintel.extractors.excel import ExcelExtractor
from docintel.extractors.image import ImageExtractor
from docintel.extractors.pdf import PdfExtractor
from docintel.extractors.text import PlainTextExtractor
from docintel.models import ExtractionResult


class DocumentBackend(Protocol):
    """Backend contract used by the domain-neutral application service."""

    @property
    def supported_extensions(self) -> tuple[str, ...]: ...

    def extract(self, source_path: str | Path, progress_callback=None) -> ExtractionResult: ...


class LegacyExtractorBackend:
    """Explicit compatibility backend for the original lightweight extractors.

    This backend is retained for migration comparisons and constrained
    environments. It is no longer the default processing path.
    """

    def __init__(self) -> None:
        self.registry = ExtractorRegistry()
        for extractor in (
            PlainTextExtractor(),
            CsvExtractor(),
            PdfExtractor(),
            ExcelExtractor(),
            ImageExtractor(),
        ):
            self.registry.register(extractor)

    @property
    def supported_extensions(self) -> tuple[str, ...]:
        return self.registry.supported_extensions

    def extract(self, source_path: str | Path, progress_callback=None) -> ExtractionResult:
        path = Path(source_path).expanduser()
        extractor = self.registry.resolve(path.suffix)
        if extractor is None:
            supported = ", ".join(self.supported_extensions) or "(none)"
            raise UnsupportedFormatError(
                f"Unsupported file extension '{path.suffix}'. Supported by the "
                f"legacy backend: {supported}"
            )
        return extractor.extract(str(path))


class DocumentIntelligence:
    """Coordinate the primary document backend behind one stable interface.

    Docling is the default conversion foundation. The legacy backend must be
    selected explicitly when it is needed for migration comparisons.
    """

    def __init__(self, backend: DocumentBackend | None = None) -> None:
        self.backend = backend if backend is not None else DoclingBackend()

    @property
    def supported_extensions(self) -> tuple[str, ...]:
        return self.backend.supported_extensions

    def extract(self, source_path: str | Path, progress_callback=None) -> ExtractionResult:
        path = Path(source_path).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"Source document does not exist: {path}")
        if not path.is_file():
            raise IsADirectoryError(f"Source path is not a file: {path}")
        if progress_callback is not None:
            try:
                return self.backend.extract(path, progress_callback=progress_callback)
            except TypeError as exc:
                if "progress_callback" not in str(exc):
                    raise
        return self.backend.extract(path)
