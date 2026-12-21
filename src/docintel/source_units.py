"""Progressive PDF page source units for the in-process record pipeline."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any


from docintel.docling_backend import DoclingBackend
from docintel.models import ExtractionResult


@dataclass(frozen=True, slots=True)
class SourceUnit:
    """One bounded piece of a source document with stable provenance."""

    unit_id: str
    index: int
    source_kind: str
    location: dict[str, Any]
    extraction: ExtractionResult


def pdf_page_count(source_path: str | Path) -> int:
    """Read PDF metadata without converting or rasterizing its pages."""
    try:
        import fitz
    except ImportError as exc:
        raise ImportError(
            "Progressive PDF discovery requires the optional 'pdf' dependency."
        ) from exc

    path = Path(source_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"PDF source does not exist: {path}")
    if path.suffix.lower() != ".pdf":
        raise ValueError("Progressive page discovery requires a PDF source.")
    with fitz.open(path) as document:
        if document.is_encrypted:
            raise ValueError("The PDF is encrypted and cannot be read without a password.")
        return len(document)


def iter_pdf_page_units(
    source_path: str | Path,
    *,
    backend: DoclingBackend | None = None,
    start_page: int = 1,
    completed_unit_ids: frozenset[str] = frozenset(),
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Extract one PDF page at a time, skipping already checkpointed pages.

    A page is a source unit, not necessarily a complete logical record. The
    record assembler decides when content spanning pages is safe to dispatch.
    """
    path = Path(source_path).expanduser().resolve()
    total_pages = pdf_page_count(path)
    if start_page < 1:
        raise ValueError("start_page must be a one-based positive page number.")
    if start_page > total_pages + 1:
        raise ValueError("start_page is beyond the end of the PDF.")

    extractor = backend or DoclingBackend()
    for page_number in range(start_page, total_pages + 1):
        unit_id = f"pdf:{page_number}"
        if unit_id in completed_unit_ids:
            continue
        if progress_callback is not None:
            progress_callback({
                "stage": "source_unit_started",
                "completed": page_number - 1,
                "total": total_pages,
                "detail": f"Extracting PDF page {page_number} of {total_pages}",
            })
        extraction = extractor.extract_page(path, page_number)
        yield SourceUnit(
            unit_id=unit_id,
            index=page_number - 1,
            source_kind="pdf_page",
            location={"page_number": page_number},
            extraction=extraction,
        )
        if progress_callback is not None:
            progress_callback({
                "stage": "source_unit_completed",
                "completed": page_number,
                "total": total_pages,
                "detail": f"PDF page {page_number} extracted",
            })



def _next_or_end(iterator: Iterator[SourceUnit]) -> SourceUnit | None:
    """Read one item from a blocking iterator without leaking StopIteration."""
    try:
        return next(iterator)
    except StopIteration:
        return None


async def iter_pdf_record_tasks(
    source_path: str | Path,
    assembler: Any,
    *,
    backend: DoclingBackend | None = None,
    start_page: int = 1,
    completed_unit_ids: frozenset[str] = frozenset(),
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
    checkpoint: Any = None,
):
    """Yield complete logical records while PDF pages are extracted in a worker.

    Page conversion runs off the event loop so the record handler can continue
    processing already discovered tasks. Incomplete trailing records remain in
    the assembler and are never dispatched merely because the PDF ended.
    """
    iterator = iter_pdf_page_units(
        source_path,
        backend=backend,
        start_page=start_page,
        completed_unit_ids=completed_unit_ids,
        progress_callback=progress_callback,
    )
    while True:
        unit = await asyncio.to_thread(_next_or_end, iterator)
        if unit is None:
            break
        for task in assembler.add(unit):
            yield task
        if checkpoint is not None:
            checkpoint.save_pending_record(
                assembler.pending_state(),
                completed_unit_id=unit.unit_id,
                next_unit_index=unit.index + 1,
            )
