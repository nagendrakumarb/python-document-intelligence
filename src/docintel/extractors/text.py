"""Dependency-free extractor for UTF-8 text and Markdown files."""

from pathlib import Path

from docintel.errors import ExtractionError
from docintel.models import ExtractionResult, ExtractedText, metadata_for


class PlainTextExtractor:
    name = "plain-text"
    extensions = (".txt", ".md", ".markdown", ".csv", ".json", ".xml", ".html")

    def extract(self, source_path: str) -> ExtractionResult:
        path = Path(source_path).expanduser()
        try:
            metadata = metadata_for(path)
            content = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise ExtractionError(f"Could not read text document '{source_path}': {exc}") from exc
        return ExtractionResult(
            metadata=metadata,
            content_type="text",
            text=(ExtractedText(text=content),) if content else (),
            engine=self.name,
        )
