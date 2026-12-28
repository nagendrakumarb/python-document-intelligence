"""Dependency-free extractor for UTF-8 text and Markdown files."""

import csv
import io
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

        if path.suffix.casefold() == ".csv":
            try:
                rows = list(csv.reader(io.StringIO(content, newline="")))
            except csv.Error as exc:
                raise ExtractionError(f"Could not parse CSV document '{source_path}': {exc}") from exc
            rows = [row for row in rows if any(cell.strip() for cell in row)]
            headers = rows[0] if rows else []
            data_rows = rows[1:] if rows else []
            rendered = "\\n".join("\\t".join(row) for row in rows)
            region = f"A1:{len(headers)}x{len(rows)}"
            return ExtractionResult(
                metadata=metadata,
                content_type="spreadsheet",
                text=(ExtractedText(text=rendered, source_region=region),) if rows else (),
                tables=({"sheet_name": "CSV", "source_region": region, "headers": headers, "rows": rows},) if rows else (),
                blocks=tuple(
                    ContentBlock(
                        block_id=f"csv-row-{index + 1}", sequence=index, kind="table",
                        source=SourceLocation(sheet_name="CSV", source_region=f"A{index + 2}:{len(headers)}{index + 2}"),
                        text="\\t".join(str(value) for value in row),
                        attributes={"headers": headers, "rows": [row], "row_index": index + 2},
                    )
                    for index, row in enumerate(data_rows)
                ),
                engine=self.name,
            )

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
