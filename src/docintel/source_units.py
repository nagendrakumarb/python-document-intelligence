"""Progressive PDF page source units for the in-process record pipeline."""

from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from docintel.cross_page_visuals import VisualFragment, associate_visual_fragments
from docintel.docling_backend import DoclingBackend
from docintel.models import (
    ContentBlock,
    ExtractedText,
    ExtractionResult,
    SourceLocation,
    metadata_for,
)

PDF_RAW_DIAGNOSTIC_PROTOCOL = 1
PDF_SOURCE_ORDER_PROTOCOL = 1

# Reserve a wide, deterministic index range for each PDF page. Content-block
# counts are unbounded in practice; the previous 1,000-block spacing could
# place a boundary association before the final block of the preceding page.
PDF_PAGE_INDEX_STRIDE = 1 << 32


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
    import fitz
    with fitz.open(path) as pdf_document:
        page_dimensions = {
            page_number: (
                float(pdf_document[page_number - 1].rect.width),
                float(pdf_document[page_number - 1].rect.height),
                int(pdf_document[page_number - 1].rotation),
            )
            for page_number in range(start_page, total_pages + 1)
        }
    for page_number in range(start_page, total_pages + 1):
        unit_id = f"pdf:{page_number}"
        if unit_id in completed_unit_ids:
            continue
        if progress_callback is not None:
            progress_callback({
                "stage": "source_unit_started",
                "completed": page_number - 1,
                "total": total_pages,
                "page_number": page_number,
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
            location={
                "page_number": page_number,
                "page_width": page_dimensions[page_number][0],
                "page_height": page_dimensions[page_number][1],
                "page_rotation": page_dimensions[page_number][2],
            },
            extraction=extraction,
        )



def _pdf_page_content_units(
    page_unit: SourceUnit,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> list[SourceUnit]:
    """Normalize one extracted page into original, provenance-preserving units."""
    extraction = page_unit.extraction
    if not extraction.blocks:
        if progress_callback is not None:
            progress_callback({
                "stage": "page_fallback_unit",
                "completed": page_unit.location["page_number"],
                "detail": (
                    f"Page {page_unit.location['page_number']}: backend supplied no normalized "
                    "content blocks. Retaining the complete page extraction as a fallback unit."
                ),
            })
        return [SourceUnit(
            unit_id=page_unit.unit_id,
            index=page_unit.index * PDF_PAGE_INDEX_STRIDE,
            source_kind=page_unit.source_kind,
            location=page_unit.location,
            extraction=extraction,
        )]

    units: list[SourceUnit] = []
    for block_index, block in enumerate(extraction.blocks):
        related_ids = {
            block.block_id, block.asset_id, *block.related_block_ids,
            *block.child_block_ids, *block.caption_block_ids,
            *block.reference_block_ids, *block.footnote_block_ids,
        }
        related_ids.discard(None)
        selected_blocks = tuple(
            candidate for candidate in extraction.blocks
            if candidate.block_id in related_ids
            or candidate.parent_block_id == block.block_id
        )
        if block not in selected_blocks:
            selected_blocks = (block, *selected_blocks)
        asset_ids = {
            candidate.asset_id or candidate.block_id
            for candidate in selected_blocks
            if candidate.kind in {"image", "visual", "composite"}
        }
        selected_images = tuple(
            image for image in extraction.images if image.get("id") in asset_ids
        )
        selected_tables = tuple(
            table for table in extraction.tables if table.get("id") in related_ids
        )
        source_text = block.text or "\\n".join(
            observation.text for observation in block.text_observations
        )
        text_segments = (
            (ExtractedText(
                text=source_text,
                page_number=page_unit.location["page_number"],
                source_region=block.source.source_region,
            ),)
            if source_text else ()
        )
        block_extraction = ExtractionResult(
            metadata=extraction.metadata,
            content_type=extraction.content_type,
            text=text_segments,
            tables=selected_tables,
            images=selected_images,
            warnings=extraction.warnings,
            engine=extraction.engine,
            blocks=selected_blocks,
        )
        if progress_callback is not None:
            observations = block.text_observations
            engines = sorted({str(item.engine) for item in observations if item.engine})
            scores = [item.confidence for item in observations if item.confidence is not None]
            confidence_text = (
                f"mean OCR confidence={sum(scores) / len(scores):.3f}"
                if scores else "OCR confidence not supplied"
            )
            compact_text = " ".join(source_text.split())
            preview = compact_text[:140] + ("…" if len(compact_text) > 140 else "")
            progress_callback({
                "stage": "content_block_inspected",
                "completed": page_unit.location["page_number"],
                "detail": (
                    f"Page {page_unit.location['page_number']}: block {block_index + 1}/"
                    f"{len(extraction.blocks)} id={block.block_id!r} ({block.kind}); "
                    f"text characters={len(source_text)}, linked images={len(selected_images)}, "
                    f"OCR observations={len(observations)}, "
                    f"OCR engines={','.join(engines) or 'none'}, {confidence_text}."
                    + (f" text preview={preview!r}." if preview else "")
                ),
            })
        units.append(SourceUnit(
            unit_id=f"{page_unit.unit_id}:block:{block_index}",
            index=(page_unit.index * PDF_PAGE_INDEX_STRIDE) + block_index,
            source_kind="pdf_content_block",
            location={
                **page_unit.location,
                "block_index": block_index,
                "fragment_index": 0,
                "block_id": block.block_id,
                "kind": block.kind,
                "bounding_box": block.source.bounding_box,
                "coordinate_origin": block.source.coordinate_origin,
            },
            extraction=block_extraction,
        ))
    return units



def _shared_pdf_image_xref_units(
    source_path: str | Path,
    first_page: SourceUnit,
    second_page: SourceUnit,
    metadata: Any,
) -> list[SourceUnit]:
    """Recover the exact original image when one PDF image object crosses pages.

    This handles non-overlapping page crops without trying to invent pixels:
    both pages must reference the same embedded image object, the placements
    must overflow opposing page edges, their horizontal transforms must match,
    and the source-image coordinate at the page seam must be continuous.
    """
    try:
        import fitz
    except ImportError:
        return []
    first_number = int(first_page.location["page_number"])
    second_number = int(second_page.location["page_number"])
    if second_number != first_number + 1:
        return []
    with fitz.open(Path(source_path).expanduser().resolve()) as document:
        first_pdf_page = document[first_number - 1]
        second_pdf_page = document[second_number - 1]
        if first_pdf_page.rotation or second_pdf_page.rotation:
            return []
        first_images = {int(item[0]): int(item[1]) for item in first_pdf_page.get_images(full=True)}
        second_images = {int(item[0]): int(item[1]) for item in second_pdf_page.get_images(full=True)}
        shared_xrefs = sorted(set(first_images) & set(second_images))
        results: list[SourceUnit] = []
        for xref in shared_xrefs:
            placements_a = first_pdf_page.get_image_rects(xref, transform=True)
            placements_b = second_pdf_page.get_image_rects(xref, transform=True)
            matched = None
            for rect_a, matrix_a in placements_a:
                for rect_b, matrix_b in placements_b:
                    # The same image placement must extend beyond the bottom of
                    # page A and above the top of page B; merely touching an edge
                    # is not sufficient evidence of a page-spanning source.
                    if rect_a.y1 <= first_pdf_page.rect.height + 1.0:
                        continue
                    if rect_b.y0 >= -1.0:
                        continue
                    width_a = rect_a.width / first_pdf_page.rect.width
                    width_b = rect_b.width / second_pdf_page.rect.width
                    center_a = rect_a.x0 + rect_a.width / 2
                    center_b = rect_b.x0 + rect_b.width / 2
                    if abs(width_a - width_b) > 0.015:
                        continue
                    if abs(center_a / first_pdf_page.rect.width - center_b / second_pdf_page.rect.width) > 0.015:
                        continue
                    # PyMuPDF's image matrices map normalized image coordinates
                    # to page coordinates. Matching scale/rotation and matching
                    # source y at the page seam proves the two visible pieces
                    # are crops of one continuous embedded image.
                    linear_a = (matrix_a.a, matrix_a.b, matrix_a.c, matrix_a.d)
                    linear_b = (matrix_b.a, matrix_b.b, matrix_b.c, matrix_b.d)
                    if any(abs(a - b) > 1e-4 for a, b in zip(linear_a, linear_b)):
                        continue
                    if abs(matrix_a.d) < 1e-9:
                        continue
                    source_y_a = (first_pdf_page.rect.height - matrix_a.f) / matrix_a.d
                    source_y_b = (0.0 - matrix_b.f) / matrix_b.d
                    if abs(source_y_a - source_y_b) > 0.015:
                        continue
                    matched = (rect_a, rect_b, matrix_a, matrix_b)
                    break
                if matched:
                    break
            if matched is None:
                continue

            try:
                pixmap = fitz.Pixmap(document, xref)
                soft_mask = first_images.get(xref, 0)
                if soft_mask:
                    mask = fitz.Pixmap(document, soft_mask)
                    pixmap = fitz.Pixmap(pixmap, mask)
                if pixmap.n - pixmap.alpha > 3:
                    pixmap = fitz.Pixmap(fitz.csRGB, pixmap)
                image_bytes = pixmap.tobytes("png")
            except (RuntimeError, ValueError, TypeError):
                continue
            encoded = base64.b64encode(image_bytes).decode("ascii")
            block_id = f"cross-page-pdf-xref:{first_number}:{second_number}:{xref}"
            rect_a, rect_b, matrix_a, matrix_b = matched
            block = ContentBlock(
                block_id=block_id,
                sequence=0,
                kind="composite",
                source=SourceLocation(
                    page_number=first_number,
                    source_region="shared_pdf_image_object_across_page_boundary",
                    coordinate_space="page",
                ),
                asset_id=f"{block_id}:asset",
                related_block_ids=(f"pdf:{first_number}", f"pdf:{second_number}"),
                attributes={
                    "association_status": "reconstructed",
                    "reconstruction_method": "shared_pdf_image_xref",
                    "source_xref": xref,
                    "source_pages": [first_number, second_number],
                    "source_fragment_ids": [
                        f"pdf:{first_number}:xref:{xref}",
                        f"pdf:{second_number}:xref:{xref}",
                    ],
                    "confidence": 0.99,
                    "requires_human_review": False,
                    "original_fragments_preserved": True,
                    "source_page_rectangles": [
                        [rect_a.x0, rect_a.y0, rect_a.x1, rect_a.y1],
                        [rect_b.x0, rect_b.y0, rect_b.x1, rect_b.y1],
                    ],
                    "source_transform": [
                        matrix_a.a, matrix_a.b, matrix_a.c,
                        matrix_a.d, matrix_a.e, matrix_a.f,
                    ],
                    "seam_source_coordinate": source_y_a,
                },
            )
            results.append(SourceUnit(
                unit_id=block_id,
                index=second_page.index * PDF_PAGE_INDEX_STRIDE - len(results) - 1,
                source_kind="cross_page_visual_composite",
                location={
                    "page_number": second_number,
                    "source_pages": [first_number, second_number],
                    "source_xref": xref,
                    "association_status": "reconstructed",
                },
                extraction=ExtractionResult(
                    metadata=metadata,
                    content_type="cross_page_visual",
                    images=({
                        "id": block.asset_id,
                        "mime_type": "image/png",
                        "data_base64": encoded,
                    },),
                    blocks=(block,),
                    engine="shared_pdf_image_xref",
                ),
            ))
        return results


def _order_cross_page_units(units: list[SourceUnit], second_page: SourceUnit) -> list[SourceUnit]:
    """Give every boundary association a unique index before the next page's blocks.

    Several independent visuals can cross the same page boundary. They share
    the same page pair, but the assembler requires strictly increasing unit
    indices; assigning one fixed boundary index makes the second association
    fail the ordering check.
    """
    first_index = second_page.index * PDF_PAGE_INDEX_STRIDE - len(units) - 1
    return [
        replace(unit, index=first_index + offset)
        for offset, unit in enumerate(units)
    ]


def _cross_page_visual_units(
    source_path: str | Path,
    first_page: SourceUnit,
    second_page: SourceUnit,
    first_units: list[SourceUnit],
    second_units: list[SourceUnit],
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> list[SourceUnit]:
    """Create logical visual associations while retaining both original pages."""
    first_visuals: list[tuple[SourceUnit, ContentBlock, dict[str, Any]]] = []
    second_visuals: list[tuple[SourceUnit, ContentBlock, dict[str, Any]]] = []
    for units, target in ((first_units, first_visuals), (second_units, second_visuals)):
        # Docling may repeat the same picture block through related text
        # references. They are one visual fragment, not distinct candidates.
        seen_fragments: set[tuple[str, str]] = set()
        for unit in units:
            for block in unit.extraction.blocks:
                if block.kind not in {"image", "visual"}:
                    continue
                asset_id = block.asset_id or block.block_id
                identity = (block.block_id, str(asset_id))
                if identity in seen_fragments:
                    continue
                asset = next(
                    (item for item in unit.extraction.images if item.get("id") == asset_id),
                    None,
                )
                if asset and asset.get("data_base64"):
                    seen_fragments.add(identity)
                    target.append((unit, block, asset))
    associations: list[SourceUnit] = []
    metadata = (
        first_units[0].extraction.metadata if first_units
        else second_units[0].extraction.metadata
    )
    exact_source_units = _shared_pdf_image_xref_units(
        source_path, first_page, second_page, metadata
    )
    if exact_source_units:
        exact_source_units = _order_cross_page_units(exact_source_units, second_page)
        if progress_callback is not None:
            for unit in exact_source_units:
                progress_callback({
                    "stage": "cross_page_visual_reconstructed",
                    "completed": int(unit.location["page_number"]),
                    "source_pages": unit.location["source_pages"],
                    "source_xref": unit.location["source_xref"],
                    "confidence": 0.99,
                    "detail": (
                        "Recovered the original embedded PDF image after verifying "
                        "shared image identity, opposing page overflow and exact "
                        "source-coordinate continuity."
                    ),
                })
        return exact_source_units
    first_number = int(first_page.location["page_number"])
    second_number = int(second_page.location["page_number"])
    first_block_counts: dict[str, int] = {}
    second_block_counts: dict[str, int] = {}
    for _, block, _ in first_visuals:
        first_block_counts[block.block_id] = first_block_counts.get(block.block_id, 0) + 1
    for _, block, _ in second_visuals:
        second_block_counts[block.block_id] = second_block_counts.get(block.block_id, 0) + 1
    for first_unit, first_block, first_asset in first_visuals:
        for second_unit, second_block, second_asset in second_visuals:
            first_box = first_unit.location.get("bounding_box")
            second_box = second_unit.location.get("bounding_box")
            # Do not discard candidates merely because margins or crop widths
            # differ. Feature registration handles scale/translation; uncertain
            # geometry is surfaced for review instead of silently rejected.
            fragment_a = VisualFragment(
                fragment_id=(
                    f"p{first_number}:{first_block.block_id}"
                    + (
                        f":asset:{first_asset.get('id') or first_asset.get('asset_id')}"
                        if first_block_counts[first_block.block_id] > 1
                        else ""
                    )
                ),
                page_number=first_number,
                data_base64=first_asset["data_base64"],
                bounding_box=first_box,
                page_width=first_page.location.get("page_width"),
                page_height=first_page.location.get("page_height"),
                coordinate_origin=first_unit.location.get("coordinate_origin"),
                page_rotation=int(first_page.location.get("page_rotation", 0)),
            )
            fragment_b = VisualFragment(
                fragment_id=(
                    f"p{second_number}:{second_block.block_id}"
                    + (
                        f":asset:{second_asset.get('id') or second_asset.get('asset_id')}"
                        if second_block_counts[second_block.block_id] > 1
                        else ""
                    )
                ),
                page_number=second_number,
                data_base64=second_asset["data_base64"],
                bounding_box=second_box,
                page_width=second_page.location.get("page_width"),
                page_height=second_page.location.get("page_height"),
                coordinate_origin=second_unit.location.get("coordinate_origin"),
                page_rotation=int(second_page.location.get("page_rotation", 0)),
            )
            result = associate_visual_fragments(fragment_a, fragment_b)
            if result.status not in {"reconstructed", "review_required"}:
                continue
            fragment_ids = result.fragment_ids
            block_id = "cross-page-visual:" + hashlib.sha256(
                "|".join(fragment_ids).encode("utf-8")
            ).hexdigest()[:20]
            reconstructed = result.status == "reconstructed" and result.composite_base64
            asset_id = f"{block_id}:asset" if reconstructed else None
            attrs = {
                "association_status": result.status,
                "confidence": result.confidence,
                "requires_human_review": result.requires_human_review,
                "fragment_ids": list(fragment_ids),
                "source_pages": [first_number, second_number],
                "reason": result.reason,
                "evidence": result.evidence or {},
                "page_rotations": [
                    first_page.location.get("page_rotation", 0),
                    second_page.location.get("page_rotation", 0),
                ],
                "original_fragments_preserved": True,
            }
            composite_block = ContentBlock(
                block_id=block_id,
                sequence=0,
                kind="composite" if reconstructed else "visual",
                source=SourceLocation(
                    page_number=first_number,
                    source_region="cross_page_visual_association",
                    coordinate_space="page",
                ),
                asset_id=asset_id,
                related_block_ids=(first_block.block_id, second_block.block_id),
                attributes=attrs,
            )
            images = ({
                "id": asset_id,
                "mime_type": result.media_type,
                "data_base64": result.composite_base64,
            },) if reconstructed else ()
            metadata = first_unit.extraction.metadata
            associations.append(SourceUnit(
                unit_id=block_id,
                index=second_page.index * PDF_PAGE_INDEX_STRIDE - 1,
                source_kind="cross_page_visual_composite" if reconstructed
                else "cross_page_visual_review",
                location={
                    "page_number": second_number,
                    "source_pages": [first_number, second_number],
                    "fragment_ids": list(fragment_ids),
                    "association_status": result.status,
                },
                extraction=ExtractionResult(
                    metadata=metadata,
                    content_type="cross_page_visual",
                    images=images,
                    blocks=(composite_block,),
                    engine="cross_page_visual_association",
                    warnings=() if reconstructed else (result.reason,),
                ),
            ))
            if progress_callback is not None:
                progress_callback({
                    "stage": "cross_page_visual_reconstructed" if reconstructed
                    else "cross_page_visual_review_required",
                    "completed": second_number,
                    "source_pages": [first_number, second_number],
                    "fragment_ids": list(fragment_ids),
                    "confidence": result.confidence,
                    "detail": result.reason,
                })
    return _order_cross_page_units(associations, second_page)


def iter_pdf_content_block_units(
    source_path: str | Path,
    *,
    backend: DoclingBackend | None = None,
    start_page: int = 1,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
) -> Iterator[SourceUnit]:
    """Stream PDF blocks with one-page look-ahead for cross-page visuals.

    Original page/block units are never replaced. A geometrically supported
    composite is emitted as an additional logical visual unit; uncertain
    candidates are emitted as review units. Only one adjacent page is buffered.
    """
    # Read one predecessor page as boundary context on resume. Its original
    # units are not replayed; only an association crossing into start_page can
    # be regenerated, so a checkpoint at page N does not hide a visual split
    # between N-1 and N. Report this look-back as context work, not as a new
    # extraction page or a regression in completed-page progress.
    def report_progress(event: dict[str, Any]) -> None:
        if progress_callback is None:
            return
        stage = event.get("stage")
        page = event.get("page_number", event.get("page"))
        if page is None and stage == "source_unit_started":
            page = int(event.get("completed", 0)) + 1
        if page is None and stage in {"content_block_inspected", "page_fallback_unit"}:
            page = event.get("completed")
        try:
            context_page = int(page) if page is not None else None
        except (TypeError, ValueError):
            context_page = None
        if context_page is not None and context_page < start_page:
            contextual = dict(event)
            contextual["stage"] = {
                "source_unit_started": "source_page_context_started",
                "source_unit_completed": "source_page_context_completed",
                "content_block_inspected": "source_page_context_block_inspected",
            }.get(stage, f"source_page_context_{stage or 'event'}")
            contextual["context_only"] = True
            contextual["context_page"] = context_page
            contextual["completed"] = start_page - 1
            contextual.pop("raw_extraction", None)
            contextual["detail"] = (
                f"Re-reading completed page {context_page} only as boundary context "
                f"for page {start_page}; it is not new document progress."
            )
            progress_callback(contextual)
            return
        progress_callback(event)

    callback = report_progress if progress_callback is not None else None
    read_start_page = max(1, start_page - 1)
    pages = iter_pdf_page_units(
        source_path, backend=backend, start_page=read_start_page,
        progress_callback=callback,
    )
    previous = _next_or_end(pages)
    if previous is None:
        return
    current = _next_or_end(pages)
    while current is not None:
        previous_units = _pdf_page_content_units(previous, callback)
        current_units = _pdf_page_content_units(current, callback)
        if int(previous.location["page_number"]) >= start_page:
            yield from previous_units
        if int(current.location["page_number"]) >= start_page:
            yield from _cross_page_visual_units(
                source_path, previous, current, previous_units, current_units,
                callback
            )
        previous = current
        current = _next_or_end(pages)
    if int(previous.location["page_number"]) >= start_page:
        yield from _pdf_page_content_units(previous, callback)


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
                assembler.checkpoint_saved()
            except Exception as exc:
                report({
                    "stage": "page_checkpoint_failed",
                    "page": page_number,
                    "error_type": type(exc).__name__,
                    "detail": f"Page {page_number}: checkpoint could not be saved: {type(exc).__name__}: {exc}",
                })
                raise
        pending_count = assembler.pending_unit_count
        pending_ids = list(assembler.pending_unit_ids)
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
            "pending_unit_ids": pending_ids,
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
        if f"pdf:{page_number}" in completed_unit_ids:
            report({
                "stage": "source_page_skipped_checkpoint_complete",
                "page": page_number,
                "detail": (
                    f"Page {page_number}: skipped because its source-unit checkpoint "
                    "is already complete; records and associations were not replayed."
                ),
            })
            continue
        if unit.unit_id in completed_unit_ids:
            report({
                "stage": "source_unit_skipped_checkpoint_complete",
                "page": page_number,
                "source_unit_id": unit.unit_id,
                "detail": f"Page {page_number}: skipped previously checkpointed source unit {unit.unit_id}.",
            })
            continue
        if current_page is not None and page_number != current_page:
            await save_page(current_page, int(page_index), current_page_records)
            current_page_records = 0
        current_page = page_number
        page_index = page_number - 1
        # Boundary evaluation is delegated to the injected record policy.
        # Source normalization and streaming telemetry remain domain-neutral.
        inspected_text = "\n".join(
            content_block.text or ""
            for content_block in unit.extraction.blocks
        )
        report({
            "stage": "record_boundary_evaluation_started",
            "completed": page_number,
            "page": page_number,
            "source_unit_id": unit.unit_id,
            "source_kind": unit.source_kind,
            "text_characters": len(inspected_text),
            "block_count": len(unit.extraction.blocks),
            "image_count": len(unit.extraction.images),
            "table_count": len(unit.extraction.tables),
            "detail": (
                f"Page {page_number}: submitted source unit {unit.unit_id} "
                f"to the configured record-boundary policy; "
                f"{len(unit.extraction.blocks)} block(s), "
                f"{len(unit.extraction.images)} image(s), "
                f"{len(unit.extraction.tables)} table(s)."
            ),
        })
        tasks = assembler.add(unit)
        current_page_records += len(tasks)
        pending_count = assembler.pending_unit_count
        if tasks:
            detail = (
                f"Page {page_number}: detector confirmed {len(tasks)} complete record(s); "
                f"{pending_count} source unit(s) remain in assembly context."
            )
        else:
            detail = (
                f"Page {page_number}: the configured policy did not confirm a complete record in this unit; "
                f"{pending_count} source unit(s) retained for cross-block/page context. Deferred, not rejected."
            )
        report({
            "stage": "record_boundary_decision",
            "completed": page_number,
            "page": page_number,
            "records_emitted_from_block": len(tasks),
            "pending_unit_count": pending_count,
            "detail": detail,
        })
        for task in tasks:
            yield task
        if checkpoint is not None:
            checkpoint.save_pending_record(
                assembler.pending_state(),
                completed_unit_id=unit.unit_id,
            )
            assembler.checkpoint_saved()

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
