"""Excel workbook extraction using optional openpyxl."""

from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from docintel.errors import ExtractionError
from docintel.models import (
    ContentBlock,
    ExtractedText,
    ExtractionResult,
    SourceLocation,
    metadata_for,
)


def _cell_value(value: Any) -> str | int | float | bool | None:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value)


class ExcelExtractor:
    name = "openpyxl"
    extensions = (".xlsx", ".xlsm")

    def extract(self, source_path: str) -> ExtractionResult:
        try:
            from openpyxl import load_workbook
            from openpyxl.utils import get_column_letter
        except ImportError as exc:
            raise ExtractionError(
                "Excel support requires openpyxl. Install with: pip install "
                "python-document-intelligence[excel]"
            ) from exc

        path = Path(source_path)
        try:
            metadata = metadata_for(path)
            workbook = load_workbook(path, read_only=True, data_only=False)
            text_segments: list[ExtractedText] = []
            tables: list[dict[str, Any]] = []
            blocks: list[ContentBlock] = []
            sequence = 0
            try:
                for worksheet in workbook.worksheets:
                    source_rows: list[list[str | int | float | bool | None]] = []
                    last_row = 0
                    last_column = 0
                    for row_number, row in enumerate(
                        worksheet.iter_rows(values_only=True), start=1
                    ):
                        values = [_cell_value(value) for value in row]
                        while values and values[-1] is None:
                            values.pop()
                        if any(value is not None for value in values):
                            last_row = row_number
                            last_column = max(last_column, len(values))
                        source_rows.append(values)

                    if last_row == 0:
                        continue
                    column_end = get_column_letter(last_column)
                    source_region = f"A1:{column_end}{last_row}"
                    rows = [
                        row[:last_column] + [None] * max(0, last_column - len(row))
                        for row in source_rows[:last_row]
                    ]
                    rendered_rows = [
                        "\\t".join("" if value is None else str(value) for value in row)
                        for row in rows
                    ]
                    rendered_text = "\\n".join(rendered_rows)
                    text_segments.append(
                        ExtractedText(
                            text=rendered_text,
                            sheet_name=worksheet.title,
                            source_region=source_region,
                        )
                    )
                    tables.append(
                        {
                            "sheet_name": worksheet.title,
                            "source_region": source_region,
                            "rows": rows,
                        }
                    )
                    blocks.append(
                        ContentBlock(
                            block_id=f"sheet-{sequence + 1}",
                            sequence=sequence,
                            kind="table",
                            source=SourceLocation(
                                sheet_name=worksheet.title,
                                source_region=source_region,
                            ),
                            text=rendered_text,
                            attributes={"rows": rows},
                        )
                    )
                    sequence += 1
            finally:
                workbook.close()
        except Exception as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise ExtractionError(f"Could not extract Excel workbook '{source_path}': {exc}") from exc

        return ExtractionResult(
            metadata=metadata,
            content_type="spreadsheet",
            text=tuple(text_segments),
            tables=tuple(tables),
            blocks=tuple(blocks),
            engine=self.name,
        )
