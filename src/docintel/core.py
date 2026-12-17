"""Application service: the single processing entrypoint for all adapters."""

from pathlib import Path

from docintel.errors import UnsupportedFormatError
from docintel.extractors.base import ExtractorRegistry
from docintel.extractors.excel import ExcelExtractor
from docintel.extractors.image import ImageExtractor
from docintel.extractors.pdf import PdfExtractor
from docintel.extractors.text import PlainTextExtractor
from docintel.models import ExtractionResult


class DocumentIntelligence:
    """Coordinate extractors while keeping adapters independent of engines."""

    def __init__(self, registry: ExtractorRegistry | None = None) -> None:
        self.registry = registry if registry is not None else ExtractorRegistry()
        if registry is None:
            for extractor in (
                PlainTextExtractor(),
                PdfExtractor(),
                ExcelExtractor(),
                ImageExtractor(),
            ):
                self.registry.register(extractor)

    @property
    def supported_extensions(self) -> tuple[str, ...]:
        return self.registry.supported_extensions

    def extract(self, source_path: str | Path) -> ExtractionResult:
        path = Path(source_path).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"Source document does not exist: {path}")
        if not path.is_file():
            raise IsADirectoryError(f"Source path is not a file: {path}")
        extractor = self.registry.resolve(path.suffix)
        if extractor is None:
            supported = ", ".join(self.supported_extensions) or "(none)"
            raise UnsupportedFormatError(
                f"Unsupported file extension '{path.suffix}'. Supported: {supported}"
            )
        return extractor.extract(str(path))
