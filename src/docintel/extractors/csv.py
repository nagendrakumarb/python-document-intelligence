"""CSV extraction with standards-compliant quoting and row provenance."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from docintel.models import (
    ContentBlock,
    ExtractedText,
    ExtractionResult,
    SourceLocation,
    metadata_for,
)


class CsvExtractor:
    name = "python_csv"
    extensions = (".csv",)

    def extract(self, source_path: str) -> ExtractionResult:
        path = Path(source_path).expanduser().resolve()
        metadata = metadata_for(path)
        text_segments: list[ExtractedText] = []
        tables: list[dict[str, Any]] = []
        blocks: list[ContentBlock] = []
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream)
            headers = next(reader, [])
            for row_number, values in enumerate(reader, start=2):
                if not values or not any(str(value).strip() for value in values):
                    continue
                row = list(values)
                row_map = {
                    str(headers[index]).strip() if index < len(headers) else f"column_{index + 1}": value
                    for index, value in enumerate(row)
                }
                region = f"row:{row_number}"
                rendered = " | ".join(f"{key}: {value}" for key, value in row_map.items())
                text_segments.append(ExtractedText(text=rendered, source_region=region))
                tables.append({"source_region": region, "headers": list(headers), "rows": [row]})
                blocks.append(ContentBlock(
                    block_id=f"csv-row-{row_number}",
                    sequence=len(blocks),
                    kind="table",
                    source=SourceLocation(source_region=region),
                    text=rendered,
                    attributes={
                        "row_number": row_number,
                        "headers": list(headers),
                        "values": row,
                        "rows": [row],
                        "raw_row": list(row),
                    },
                ))
        return ExtractionResult(
            metadata=metadata,
            content_type="spreadsheet",
            text=tuple(text_segments),
            tables=tuple(tables),
            blocks=tuple(blocks),
            engine=self.name,
        )
