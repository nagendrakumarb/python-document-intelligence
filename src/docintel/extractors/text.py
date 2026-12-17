"""Dependency-free extractor for UTF-8 text and Markdown files."""

from pathlib import Path

from docintel.errors import ExtractionError
from docintel.models import (
    ContentBlock,
    ExtractedText,
    ExtractionResult,
    SourceLocation,
    metadata_for,
)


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

        text_segments = (ExtractedText(text=content),) if content else ()
        blocks = (
            ContentBlock(
                block_id="text-1",
                sequence=0,
                kind="text",
                source=SourceLocation(source_region="entire document"),
                text=content,
            ),
        ) if content else ()
        return ExtractionResult(
            metadata=metadata,
            content_type="text",
            text=text_segments,
            blocks=blocks,
            engine=self.name,
        )
