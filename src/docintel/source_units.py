"""Progressive PDF page source units for the in-process record pipeline."""

from __future__ import annotations

import asyncio
import base64
import csv
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from docintel.docling_backend import DoclingBackend
from docintel.models import (
    ContentBlock,
    ExtractedText,
    ExtractionResult,
    SourceLocation,
    metadata_for,
)


PDF_RAW_DIAGNOSTIC_PROTOCOL = 1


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
        if progress_callback is not None:
            block_kinds: dict[str, int] = {}
            for block in extraction.blocks:
                block_kinds[block.kind] = block_kinds.get(block.kind, 0) + 1
            observation_count = sum(
                len(block.text_observations) for block in extraction.blocks
            )
            text_characters = sum(len(item.text) for item in extraction.text)
            warning_count = len(extraction.warnings)
            progress_callback({
                "stage": "source_unit_completed",
                "completed": page_number,
                "total": total_pages,
                "page_number": page_number,
                "engine": extraction.engine,
                "block_count": len(extraction.blocks),
                "block_kinds": block_kinds,
                "image_count": len(extraction.images),
                "table_count": len(extraction.tables),
                "text_characters": text_characters,
                "ocr_observation_count": observation_count,
                "warning_count": warning_count,
                # Preserve the complete backend page result before block splitting,
                # question detection, or record assembly can transform it.
                "raw_extraction": extraction.to_dict(),
                "detail": (
                    f"Page {page_number} extraction completed using "
                    f"{extraction.engine or 'an unspecified backend'}: "
                    f"{len(extraction.blocks)} normalized block(s) {block_kinds}, "
                    f"{text_characters} extracted text character(s), "
                    f"{len(extraction.images)} image asset(s), "
                    f"{len(extraction.tables)} table(s), "
                    f"{observation_count} OCR text observation(s), "
                    f"{warning_count} warning(s). "
                    + (
                        "No normalized content blocks were supplied; the page payload "
                        "will be retained as one fallback unit."
                        if not extraction.blocks else
                        "OCR observations describe backend output only; zero observations "
                        "does not establish that OCR was attempted or failed."
                    )
                ),
            })

        # Publish the original backend page payload before yielding it to the
        # content-block splitter or any downstream question-boundary logic.
        yield SourceUnit(
            unit_id=unit_id,
            index=page_number - 1,
            source_kind="pdf_page",
            location={"page_number": page_number},
            extraction=extraction,
        )


def iter_pdf_content_block_units(
    source_path: str | Path,
    *,
    backend: DoclingBackend | None = None,
    start_page: int = 1,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Yield ordered PDF content blocks as bounded units within each page.

    Text, tables and visual blocks are dispatched separately while image assets
    referenced by a block remain attached to that block's unit. Page and block
    provenance are retained, allowing a boundary detector to identify several
    records on one page or carry an unfinished record into the next page.
    Pages without normalized blocks fall back to a single page unit so content
    is never silently discarded.
    """
    for page_unit in iter_pdf_page_units(
        source_path,
        backend=backend,
        start_page=start_page,
        progress_callback=progress_callback,
    ):
        extraction = page_unit.extraction
        if not extraction.blocks:
            if progress_callback is not None:
                progress_callback({
                    "stage": "page_fallback_unit",
                    "completed": page_unit.location["page_number"],
                    "detail": (
                        f"Page {page_unit.location['page_number']}: backend supplied no normalized "
                        "content blocks. Retaining the complete page extraction as a fallback unit; "
                        "question detection will use only the text/metadata present in that payload."
                    ),
                })
            yield SourceUnit(
                unit_id=page_unit.unit_id,
                index=page_unit.index * 1_000_000,
                source_kind=page_unit.source_kind,
                location=page_unit.location,
                extraction=extraction,
            )
            continue

        for block_index, block in enumerate(extraction.blocks):
            related_ids = {
                block.block_id,
                block.asset_id,
                *block.related_block_ids,
                *block.child_block_ids,
                *block.caption_block_ids,
                *block.reference_block_ids,
                *block.footnote_block_ids,
            }
            related_ids.discard(None)
            selected_blocks = tuple(
                candidate
                for candidate in extraction.blocks
                if candidate.block_id in related_ids
                or candidate.parent_block_id == block.block_id
            )
            if block not in selected_blocks:
                selected_blocks = (block, *selected_blocks)
            asset_ids = {
                candidate.asset_id or candidate.block_id
                for candidate in selected_blocks
                if candidate.kind in {"image", "visual"}
            }
            selected_images = tuple(
                image for image in extraction.images
                if image.get("id") in asset_ids
            )
            selected_tables = tuple(
                table for table in extraction.tables
                if table.get("id") in related_ids
            )

            # A single Docling text/ OCR block can contain several numbered
            # questions. Split only at clear line-start markers, retaining the
            # original block metadata and any visual/image relationship.
            source_text = block.text or "\n".join(
                observation.text for observation in block.text_observations
            )
            if block.text is not None:
                fragments = _split_numbered_question_text(source_text)
                fragment_observations = [block.text_observations] * len(fragments)
            elif block.text_observations:
                # OCR text often arrives as observations attached to an image.
                # Split those observations without detaching their engine,
                # confidence, or visual-block relationship.
                split_observations = [
                    (observation, fragment)
                    for observation in block.text_observations
                    for fragment in _split_numbered_question_text(observation.text)
                ]
                fragments = tuple(fragment for _, fragment in split_observations)
                fragment_observations = [
                    (replace(observation, text=fragment),)
                    for observation, fragment in split_observations
                ]
            else:
                fragments = (source_text,)
                fragment_observations = [block.text_observations]
            for fragment_index, fragment in enumerate(fragments):
                fragment_block = replace(
                    block,
                    block_id=(
                        block.block_id
                        if len(fragments) == 1
                        else f"{block.block_id}:question:{fragment_index}"
                    ),
                    text=fragment if block.text is not None else None,
                    text_observations=fragment_observations[fragment_index],
                    source=replace(
                        block.source,
                        source_region=(
                            f"{block.source.source_region}:question:{fragment_index}"
                            if len(fragments) > 1 and block.source.source_region
                            else block.source.source_region
                        ),
                    ),
                    attributes={
                        **(block.attributes or {}),
                        **({"source_block_id": block.block_id} if len(fragments) > 1 else {}),
                    },
                )
                fragment_blocks = tuple(
                    fragment_block if candidate.block_id == block.block_id else candidate
                    for candidate in selected_blocks
                )
                text_segments = (
                    (ExtractedText(
                        text=fragment,
                        page_number=page_unit.location["page_number"],
                        source_region=fragment_block.source.source_region,
                    ),)
                    if fragment
                    else ()
                )
                block_extraction = ExtractionResult(
                    metadata=extraction.metadata,
                    content_type=extraction.content_type,
                    text=text_segments,
                    tables=selected_tables,
                    images=selected_images,
                    warnings=extraction.warnings,
                    engine=extraction.engine,
                    blocks=fragment_blocks,
                )
                if progress_callback is not None:
                    observations = fragment_block.text_observations
                    engines = sorted({str(item.engine) for item in observations if item.engine})
                    scores = [item.confidence for item in observations if item.confidence is not None]
                    confidence_text = (
                        f"mean OCR confidence={sum(scores) / len(scores):.3f}"
                        if scores else "OCR confidence not supplied"
                    )
                    text_preview = " ".join(fragment.split())[:140]
                    if len(" ".join(fragment.split())) > 140:
                        text_preview += "…"
                    observation_previews = [
                        " ".join(item.text.split())[:80]
                        for item in observations[:2]
                        if item.text.strip()
                    ]
                    preview_detail = (
                        f" text preview={text_preview!r}." if text_preview else ""
                    )
                    if observation_previews:
                        preview_detail += f" OCR text preview={observation_previews!r}."
                    progress_callback({
                        "stage": "content_block_inspected",
                        "completed": page_unit.location["page_number"],
                        "detail": (
                            f"Page {page_unit.location['page_number']}: block {block_index + 1}/"
                            f"{len(extraction.blocks)} id={block.block_id!r} ({block.kind}); "
                            f"text characters={len(fragment)}, linked images={len(selected_images)}, "
                            f"OCR observations={len(observations)}, "
                            f"OCR engines={','.join(engines) or 'none'}, {confidence_text}."
                            f"{preview_detail}"
                        ),
                    })
                yield SourceUnit(
                    unit_id=(
                        f"{page_unit.unit_id}:block:{block_index}"
                        + (f":part:{fragment_index}" if len(fragments) > 1 else "")
                    ),
                    index=(page_unit.index * 1_000_000) + (block_index * 1_000) + fragment_index,
                    source_kind="pdf_content_block",
                    location={
                        "page_number": page_unit.location["page_number"],
                        "block_index": block_index,
                        "fragment_index": fragment_index,
                        "block_id": block.block_id,
                        "kind": block.kind,
                        "bounding_box": block.source.bounding_box,
                    },
                    extraction=block_extraction,
                )



_QUESTION_MARKER_LINE = re.compile(
    r"^\s*(?:(?:question|q)\s*\d{1,4}(?:\s*[.)/:\-]\s*|\s+|$)|\d{1,4}\s*[.)/:\-]\s*)",
    re.IGNORECASE,
)


def _split_numbered_question_text(text: str) -> tuple[str, ...]:
    """Split a block at multiple unambiguous numbered question starts."""
    lines = text.splitlines(keepends=True)
    starts = [
        index for index, line in enumerate(lines)
        if _QUESTION_MARKER_LINE.match(line)
    ]
    if len(starts) < 2:
        return (text,)
    fragments: list[str] = []
    prefix = "".join(lines[:starts[0]])
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(lines)
        fragment = "".join(lines[start:end])
        if index == 0 and prefix.strip():
            fragment = prefix + fragment
        fragments.append(fragment)
    return tuple(fragments)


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
    """Yield records from ordered PDF blocks and report each page terminal outcome.

    A page is terminal only after all its blocks have been assembled and its
    pending cross-page context has been checkpointed. A lack of emitted records
    is reported as an observed outcome, never assigned an invented cause.
    """
    current_page: int | None = None
    page_index: int | None = None
    current_page_records = 0

    def report(event: dict[str, Any]) -> None:
        if progress_callback is not None:
            progress_callback(event)

    async def save_page(page_number: int, zero_based_index: int, record_count: int) -> None:
        if checkpoint is not None:
            try:
                checkpoint.save_pending_record(
                    assembler.pending_state(),
                    completed_unit_id=f"pdf:{page_number}",
                    next_unit_index=zero_based_index + 1,
                )
            except Exception as exc:
                report({
                    "stage": "page_checkpoint_failed",
                    "page": page_number,
                    "error_type": type(exc).__name__,
                    "detail": f"Page {page_number}: checkpoint could not be saved: {type(exc).__name__}: {exc}",
                })
                raise
        pending = tuple(assembler.pending_units)
        pending_count = len(pending)
        if record_count and pending_count:
            outcome = "records_emitted_and_context_retained"
            explanation = "Complete record(s) were emitted; additional source context remains pending across units."
        elif record_count:
            outcome = "records_emitted"
            explanation = "One or more complete record(s) were emitted from this page; no assembly context remains pending."
        elif pending_count:
            outcome = "context_retained_pending_boundary"
            explanation = "No complete record was emitted from this page; source context remains pending because no boundary was confirmed."
        else:
            outcome = "no_record_or_pending_context"
            explanation = "No record was emitted and no source context remains pending. The available diagnostics do not establish a more specific cause."
        report({
            "stage": "page_processing_outcome",
            "completed": page_number,
            "page": page_number,
            "outcome": outcome,
            "records_emitted": record_count,
            "pending_unit_count": pending_count,
            "pending_unit_ids": [unit.unit_id for unit in pending],
            "detail": f"Page {page_number}: {explanation}",
        })
        report({
            "stage": "page_context_persisted",
            "completed": page_number,
            "page": page_number,
            "pending_unit_count": pending_count,
            "detail": f"Page {page_number}: assembly context checkpointed; {pending_count} source unit(s) retained.",
        })

    for unit_id in sorted(completed_unit_ids):
        if unit_id.startswith("pdf:"):
            try:
                completed_page = int(unit_id.split(":", 1)[1])
            except ValueError:
                continue
            if completed_page < start_page:
                report({
                    "stage": "source_page_skipped_checkpoint_complete",
                    "page": completed_page,
                    "detail": f"Page {completed_page}: skipped because its source-unit checkpoint is already complete.",
                })

    iterator = iter_pdf_content_block_units(
        source_path,
        backend=backend,
        start_page=start_page,
        progress_callback=progress_callback,
    )
    while True:
        unit = await asyncio.to_thread(_next_or_end, iterator)
        if unit is None:
            break
        page_number = int(unit.location.get("page_number", 1))
        if current_page is not None and page_number != current_page:
            await save_page(current_page, int(page_index), current_page_records)
            current_page_records = 0
        current_page = page_number
        page_index = page_number - 1
        # Report the actual inputs presented to question detection for this
        # source block. Page extraction progress alone is not evidence that
        # question recognition ran or that a question marker was found.
        block_texts = []
        ocr_observation_count = 0
        visual_block_count = 0
        for content_block in unit.extraction.blocks:
            if content_block.text:
                block_texts.append(content_block.text)
            if content_block.text_observations:
                ocr_observation_count += len(content_block.text_observations)
                block_texts.extend(
                    observation.text for observation in content_block.text_observations
                )
            if content_block.kind in {"image", "visual", "composite"}:
                visual_block_count += 1
        inspected_text = "\\n".join(block_texts)
        marker_lines = [
            line.strip() for line in inspected_text.splitlines()
            if _QUESTION_MARKER_LINE.match(line)
        ]
        report({
            "stage": "question_scan_completed",
            "completed": page_number,
            "page": page_number,
            "block_id": unit.location.get("block_id", unit.unit_id),
            "text_characters": len(inspected_text),
            "question_marker_count": len(marker_lines),
            "ocr_observation_count": ocr_observation_count,
            "visual_block_count": visual_block_count,
            "detail": (
                f"Page {page_number}: question boundary scan executed for "
                f"{unit.location.get('block_id', unit.unit_id)}; "
                f"inspected {len(inspected_text)} text characters, "
                f"found {len(marker_lines)} numbered question marker(s), "
                f"received {ocr_observation_count} OCR observation(s), "
                f"and retained {visual_block_count} visual block(s)."
                + (
                    f" Marker examples: {marker_lines[:3]!r}."
                    if marker_lines else
                    " No numbered question marker was present in the text supplied to the detector."
                )
            ),
        })
        tasks = assembler.add(unit)
        current_page_records += len(tasks)
        pending_count = len(assembler.pending_units)
        if tasks:
            detail = (
                f"Page {page_number}: detector confirmed {len(tasks)} complete record(s); "
                f"{pending_count} source unit(s) remain in assembly context."
            )
        else:
            detail = (
                f"Page {page_number}: no confirmed question boundary in this block; "
                f"{pending_count} source unit(s) retained for cross-block/page context. Deferred, not rejected."
            )
        report({
            "stage": "question_boundary_decision",
            "completed": page_number,
            "page": page_number,
            "records_emitted_from_block": len(tasks),
            "pending_unit_count": pending_count,
            "detail": detail,
        })
        for task in tasks:
            yield task

    if current_page is not None and page_index is not None:
        final_tasks = assembler.flush()
        current_page_records += len(final_tasks)
        for task in final_tasks:
            yield task
        await save_page(current_page, page_index, current_page_records)

def iter_csv_row_units(
    source_path: str | Path,
    *,
    encoding: str = "utf-8-sig",
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Read CSV incrementally, yielding one logical CSV row per source unit.

    The standard CSV reader handles quoted commas and embedded newlines without
    loading the entire file into memory. Header and row structure stay attached.
    """
    path = Path(source_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"CSV source does not exist: {path}")
    if path.suffix.lower() != ".csv":
        raise ValueError("CSV row discovery requires a .csv source.")

    metadata = metadata_for(path)
    with path.open("r", encoding=encoding, newline="") as stream:
        reader = csv.reader(stream)
        try:
            headers = next(reader)
        except StopIteration:
            return
        for row_index, values in enumerate(reader, start=2):
            row_values = list(values)
            row_map = {
                headers[index] if index < len(headers) else f"column_{index + 1}": value
                for index, value in enumerate(row_values)
            }
            text = " | ".join(
                f"{key}: {value}" for key, value in row_map.items()
            )
            region = f"row:{row_index}"
            block = ContentBlock(
                block_id=f"csv-row-{row_index}",
                sequence=0,
                kind="table",
                source=SourceLocation(source_region=region),
                text=text,
                attributes={
                    "row_number": row_index,
                    "headers": list(headers),
                    "values": row_values,
                },
            )
            extraction = ExtractionResult(
                metadata=metadata,
                content_type="csv",
                text=(ExtractedText(text=text, source_region=region),),
                blocks=(block,),
                engine="csv_stream",
            )
            yield SourceUnit(
                unit_id=f"csv:{row_index}",
                index=row_index - 2,
                source_kind="csv_row",
                location={"row_number": row_index, "headers": list(headers)},
                extraction=extraction,
            )
            if progress_callback is not None:
                progress_callback({
                    "stage": "source_unit_completed",
                    "completed": row_index - 1,
                    "detail": f"CSV data row {row_index - 1} read",
                })


def iter_text_chunk_units(
    source_path: str | Path,
    *,
    chunk_size: int = 16_384,
    encoding: str = "utf-8",
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Read plain text and Markdown in bounded character chunks."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer.")
    path = Path(source_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Text source does not exist: {path}")
    if path.suffix.lower() not in {".txt", ".md", ".markdown"}:
        raise ValueError("Text chunk discovery supports .txt, .md, and .markdown.")

    metadata = metadata_for(path)
    with path.open("r", encoding=encoding, newline="") as stream:
        offset = 0
        chunk_index = 0
        while chunk := stream.read(chunk_size):
            end = offset + len(chunk)
            region = f"characters:{offset}-{end}"
            block = ContentBlock(
                block_id=f"text-chunk-{chunk_index}",
                sequence=0,
                kind="text",
                source=SourceLocation(source_region=region),
                text=chunk,
            )
            extraction = ExtractionResult(
                metadata=metadata,
                content_type=path.suffix.lower().lstrip("."),
                text=(ExtractedText(text=chunk, source_region=region),),
                blocks=(block,),
                engine="text_stream",
            )
            yield SourceUnit(
                unit_id=f"text:{chunk_index}",
                index=chunk_index,
                source_kind="text_chunk",
                location={"start_character": offset, "end_character": end},
                extraction=extraction,
            )
            chunk_index += 1
            offset = end
            if progress_callback is not None:
                progress_callback({
                    "stage": "source_unit_completed",
                    "completed": chunk_index,
                    "detail": f"Text chunk {chunk_index} read through character {offset}",
                })



def iter_excel_row_units(
    source_path: str | Path,
    *,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Read workbook rows in read-only mode, one worksheet row per source unit."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ImportError(
            "Progressive Excel discovery requires the optional 'excel' dependency."
        ) from exc

    path = Path(source_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Excel source does not exist: {path}")
    if path.suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ValueError("Progressive Excel row discovery supports .xlsx and .xlsm.")
    metadata = metadata_for(path)
    workbook = load_workbook(path, read_only=True, data_only=False)
    unit_index = 0
    try:
        for worksheet in workbook.worksheets:
            rows = worksheet.iter_rows(values_only=True)
            headers = list(next(rows, ()) or ())
            for row_number, values in enumerate(rows, start=2):
                row_values = list(values)
                row_map = {
                    str(headers[index]) if index < len(headers) and headers[index] is not None
                    else f"column_{index + 1}": value
                    for index, value in enumerate(row_values)
                }
                text = " | ".join(
                    f"{key}: {value}" for key, value in row_map.items()
                )
                region = f"{worksheet.title}!row:{row_number}"
                block = ContentBlock(
                    block_id=f"excel-{unit_index}",
                    sequence=0,
                    kind="table",
                    source=SourceLocation(
                        sheet_name=worksheet.title,
                        source_region=region,
                    ),
                    text=text,
                    attributes={
                        "row_number": row_number,
                        "headers": headers,
                        "values": row_values,
                    },
                )
                extraction = ExtractionResult(
                    metadata=metadata,
                    content_type="excel",
                    text=(ExtractedText(
                        text=text,
                        sheet_name=worksheet.title,
                        source_region=region,
                    ),),
                    blocks=(block,),
                    engine="openpyxl_stream",
                )
                yield SourceUnit(
                    unit_id=f"excel:{worksheet.title}:{row_number}",
                    index=unit_index,
                    source_kind="excel_row",
                    location={
                        "sheet_name": worksheet.title,
                        "row_number": row_number,
                        "headers": headers,
                    },
                    extraction=extraction,
                )
                unit_index += 1
                if progress_callback is not None:
                    progress_callback({
                        "stage": "source_unit_completed",
                        "completed": unit_index,
                        "detail": f"Worksheet {worksheet.title}, row {row_number}",
                    })
    finally:
        workbook.close()


def iter_word_block_units(
    source_path: str | Path,
    *,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Stream DOCX paragraphs and tables in document order, retaining inline images."""
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:
        raise ImportError(
            "Progressive Word discovery requires the optional 'office' dependency."
        ) from exc

    path = Path(source_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Word source does not exist: {path}")
    if path.suffix.lower() != ".docx":
        raise ValueError("Progressive Word block discovery supports .docx.")
    metadata = metadata_for(path)
    document = Document(path)
    body = document.element.body
    unit_index = 0
    for child in body.iterchildren():
        if child.tag.endswith("}p"):
            paragraph = Paragraph(child, document)
            text = paragraph.text
            image_assets: list[dict[str, Any]] = []
            image_blocks: list[ContentBlock] = []
            for image_index, blip in enumerate(child.xpath(".//a:blip")):
                relationship_id = blip.get(
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
                )
                if not relationship_id:
                    continue
                part = document.part.related_parts.get(relationship_id)
                if part is None:
                    continue
                image_id = f"word-{unit_index}-image-{image_index}"
                blob = part.blob
                image_assets.append({
                    "id": image_id,
                    "mime_type": getattr(part, "content_type", None),
                    "data_base64": base64.b64encode(blob).decode("ascii"),
                })
                image_blocks.append(ContentBlock(
                    block_id=image_id,
                    sequence=image_index + 1,
                    kind="image",
                    source=SourceLocation(source_region=f"paragraph:{unit_index}"),
                    asset_id=image_id,
                    attributes={"relationship_id": relationship_id},
                ))
            blocks = [ContentBlock(
                block_id=f"word-paragraph-{unit_index}",
                sequence=0,
                kind="text" if text else "visual",
                source=SourceLocation(source_region=f"paragraph:{unit_index}"),
                text=text or None,
                child_block_ids=tuple(block.block_id for block in image_blocks),
            ), *image_blocks]
            extraction = ExtractionResult(
                metadata=metadata,
                content_type="docx",
                text=(ExtractedText(text=text, source_region=f"paragraph:{unit_index}"),) if text else (),
                images=tuple(image_assets),
                blocks=tuple(blocks),
                engine="python_docx_stream",
            )
            location = {"paragraph_index": unit_index}
        elif child.tag.endswith("}tbl"):
            table = Table(child, document)
            rows = [[cell.text for cell in row.cells] for row in table.rows]
            text = "\\n".join(" | ".join(row) for row in rows)
            region = f"table:{unit_index}"
            block = ContentBlock(
                block_id=f"word-table-{unit_index}",
                sequence=0,
                kind="table",
                source=SourceLocation(source_region=region),
                text=text,
                attributes={"rows": rows},
            )
            extraction = ExtractionResult(
                metadata=metadata,
                content_type="docx",
                text=(ExtractedText(text=text, source_region=region),) if text else (),
                tables=({"id": block.block_id, "rows": rows},),
                blocks=(block,),
                engine="python_docx_stream",
            )
            location = {"table_index": unit_index}
        else:
            continue
        yield SourceUnit(
            unit_id=f"docx:block:{unit_index}",
            index=unit_index,
            source_kind="word_block",
            location=location,
            extraction=extraction,
        )
        unit_index += 1
        if progress_callback is not None:
            progress_callback({
                "stage": "source_unit_completed",
                "completed": unit_index,
                "detail": f"Word block {unit_index} read",
            })


def iter_powerpoint_slide_units(
    source_path: str | Path,
    *,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Read one PPTX slide at a time, preserving ordered text, tables and images."""
    try:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
    except ImportError as exc:
        raise ImportError(
            "Progressive PowerPoint discovery requires the optional 'office' dependency."
        ) from exc

    path = Path(source_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"PowerPoint source does not exist: {path}")
    if path.suffix.lower() != ".pptx":
        raise ValueError("Progressive PowerPoint slide discovery supports .pptx.")
    metadata = metadata_for(path)
    presentation = Presentation(path)
    for slide_index, slide in enumerate(presentation.slides):
        text_parts: list[str] = []
        tables: list[dict[str, Any]] = []
        images: list[dict[str, Any]] = []
        blocks: list[ContentBlock] = []
        for shape_index, shape in enumerate(slide.shapes):
            shape_id = f"pptx-slide-{slide_index + 1}-shape-{shape_index}"
            if getattr(shape, "has_text_frame", False) and shape.text.strip():
                text_parts.append(shape.text)
                blocks.append(ContentBlock(
                    block_id=shape_id,
                    sequence=shape_index,
                    kind="text",
                    source=SourceLocation(source_region=f"slide:{slide_index + 1}"),
                    text=shape.text,
                    attributes={"shape_type": str(shape.shape_type)},
                ))
            if getattr(shape, "has_table", False):
                rows = [
                    [cell.text for cell in row.cells]
                    for row in shape.table.rows
                ]
                tables.append({"id": shape_id, "rows": rows})
                table_text = "\\n".join(" | ".join(row) for row in rows)
                blocks.append(ContentBlock(
                    block_id=f"{shape_id}-table",
                    sequence=shape_index,
                    kind="table",
                    source=SourceLocation(source_region=f"slide:{slide_index + 1}"),
                    text=table_text,
                    attributes={"rows": rows},
                ))
                text_parts.append(table_text)
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                image_id = f"{shape_id}-image"
                image = shape.image
                images.append({
                    "id": image_id,
                    "mime_type": image.content_type,
                    "data_base64": base64.b64encode(image.blob).decode("ascii"),
                })
                blocks.append(ContentBlock(
                    block_id=image_id,
                    sequence=shape_index,
                    kind="image",
                    source=SourceLocation(source_region=f"slide:{slide_index + 1}"),
                    asset_id=image_id,
                    attributes={"filename": image.filename},
                ))
        full_text = "\\n".join(text_parts)
        region = f"slide:{slide_index + 1}"
        extraction = ExtractionResult(
            metadata=metadata,
            content_type="pptx",
            text=(ExtractedText(text=full_text, source_region=region),) if full_text else (),
            tables=tuple(tables),
            images=tuple(images),
            blocks=tuple(blocks),
            engine="python_pptx_stream",
        )
        yield SourceUnit(
            unit_id=f"pptx:slide:{slide_index + 1}",
            index=slide_index,
            source_kind="powerpoint_slide",
            location={"slide_number": slide_index + 1},
            extraction=extraction,
        )
        if progress_callback is not None:
            progress_callback({
                "stage": "source_unit_completed",
                "completed": slide_index + 1,
                "total": len(presentation.slides),
                "detail": f"PowerPoint slide {slide_index + 1} read",
            })


def iter_image_source_units(
    source_path: str | Path,
    *,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Yield a standalone image as one visual-first source unit.

    The original image remains attached to the visual block. OCR is deliberately
    not run here: downstream intelligence can decide whether OCR, preprocessing,
    or visual reasoning is appropriate without losing the source image.
    """
    try:
        from PIL import Image
    except ImportError as exc:
        raise ImportError(
            "Progressive image discovery requires the optional 'images' dependency."
        ) from exc

    path = Path(source_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Image source does not exist: {path}")
    if path.suffix.lower() not in {
        ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"
    }:
        raise ValueError("Unsupported standalone image format.")

    metadata = metadata_for(path)
    with Image.open(path) as image:
        width, height = image.size
        image_format = (image.format or path.suffix.lstrip(".")).lower()
        mime_type = Image.MIME.get(image.format, "application/octet-stream")
        image.load()
        from io import BytesIO

        buffer = BytesIO()
        image.save(buffer, format=image.format or "PNG")
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")

    asset_id = "image:source"
    block = ContentBlock(
        block_id=asset_id,
        sequence=0,
        kind="image",
        source=SourceLocation(source_region="image:full"),
        asset_id=asset_id,
        attributes={"width": width, "height": height, "format": image_format},
    )
    extraction = ExtractionResult(
        metadata=metadata,
        content_type=f"image/{image_format}",
        images=({
            "id": asset_id,
            "mime_type": mime_type,
            "data_base64": encoded,
        },),
        blocks=(block,),
        engine="image_source",
    )
    yield SourceUnit(
        unit_id="image:0",
        index=0,
        source_kind="image",
        location={"width": width, "height": height, "format": image_format},
        extraction=extraction,
    )
    if progress_callback is not None:
        progress_callback({
            "stage": "source_unit_completed",
            "completed": 1,
            "total": 1,
            "detail": "Original image retained as a visual source unit",
        })



def iter_document_source_units(
    source_path: str | Path,
    *,
    backend: DoclingBackend | None = None,
    text_chunk_size: int = 16_384,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Dispatch a document to its bounded, format-aware progressive reader.

    This is the common discovery entry point for local pipelines. It preserves
    each format's native unit boundary (PDF content block, office block/slide,
    spreadsheet/CSV row, text chunk, or original image) and does not assume
    that the source contains questions or any other particular domain record.
    """
    path = Path(source_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Document source does not exist: {path}")
    suffix = path.suffix.lower()

    if suffix == ".pdf":
        yield from iter_pdf_content_block_units(
            path, backend=backend, progress_callback=progress_callback
        )
    elif suffix == ".csv":
        yield from iter_csv_row_units(path, progress_callback=progress_callback)
    elif suffix in {".txt", ".md", ".markdown"}:
        yield from iter_text_chunk_units(
            path,
            chunk_size=text_chunk_size,
            progress_callback=progress_callback,
        )
    elif suffix in {".xlsx", ".xlsm"}:
        yield from iter_excel_row_units(path, progress_callback=progress_callback)
    elif suffix == ".docx":
        yield from iter_word_block_units(path, progress_callback=progress_callback)
    elif suffix == ".pptx":
        yield from iter_powerpoint_slide_units(path, progress_callback=progress_callback)
    elif suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}:
        yield from iter_image_source_units(path, progress_callback=progress_callback)
    else:
        raise ValueError(
            f"No progressive source-unit adapter is registered for '{suffix or '[no extension]'}'. "
            "Supported formats: PDF, DOCX, PPTX, XLSX, XLSM, CSV, TXT, Markdown, "
            "PNG, JPG, TIFF, BMP, and WEBP."
        )
