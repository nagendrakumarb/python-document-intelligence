"""High-level document orchestration and context-aware routing."""

from __future__ import annotations

import base64
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar

from docintel.checkpoint import extraction_from_dict, load_checkpoint, save_checkpoint
from docintel.core import DocumentIntelligence
from docintel.errors import ExtractionError
from docintel.models import (
    ContentBlock,
    ContentRecord,
    DocumentAnalysis,
    DocumentContext,
    ExtractionResult,
    ProcessingDecision,
    ProcessingPlan,
)
from docintel.ocr import OCRManager
from docintel.vision import VisualUnderstandingManager


class ContextualProcessingManager:
    """Create conservative routes without detaching related visual and text content.

    This initial policy layer is deterministic. A future vision/multimodal
    decision provider can replace or augment it after benchmark validation.
    """

    def create_plan(self, context: DocumentContext) -> ProcessingPlan:
        """Propose processing actions for each normalized content block."""
        decisions: list[ProcessingDecision] = []

        for block in sorted(context.blocks, key=lambda item: item.sequence):
            if block.kind == "text":
                actions = ("native_text",)
                rationale = "The block is already represented as native text."
                review = False
            elif block.kind == "table":
                actions = ("table_structure",)
                rationale = "Preserve the table as a structured unit."
                review = False
            elif block.kind in {"visual", "composite"}:
                actions = ("ocr", "visual_understanding", "multimodal_understanding")
                rationale = (
                    "Keep text observations and visual relationships together; "
                    "do not flatten this content into independent text."
                )
                review = True
            elif block.kind == "image":
                actions = ("ocr", "visual_understanding")
                rationale = (
                    "Inspect both visible text and visual content while retaining "
                    "the original image and its coordinates."
                )
                review = True
            else:
                actions = ("preserve_only", "human_review")
                rationale = "The content type is uncertain; preserve it for inspection."
                review = True

            decisions.append(
                ProcessingDecision(
                    block_id=block.block_id,
                    actions=actions,
                    rationale=rationale,
                    requires_human_review=review,
                )
            )

        warnings = list(context.warnings)
        if not context.blocks:
            warnings.append(
                "The selected conversion backend did not expose normalized content blocks."
            )

        return ProcessingPlan(decisions=tuple(decisions), warnings=tuple(warnings))


class ContentInterpreter:
    """Build source-traceable logical records without assuming a document domain.

    This stage identifies safe structural units only. Semantic labels such as
    question, invoice, or contract clause require a later interpretation
    provider and are never guessed from file format or numbering patterns.
    """

    _SOURCE_ROLE_MAP: ClassVar[dict[str, str]] = {
        "title": "title",
        "section_header": "heading",
        "paragraph": "paragraph",
        "text": "text",
        "list_item": "list_item",
        "caption": "caption",
        "footnote": "footnote",
        "page_header": "page_header",
        "page_footer": "page_footer",
        "formula": "formula",
        "code": "code",
        "picture": "figure",
        "chart": "chart",
    }

    _RECORD_TYPES: ClassVar[dict[str, str]] = {
        "text": "text_block",
        "table": "table",
        "image": "figure",
        "visual": "visual_group",
        "composite": "composite_group",
        "unknown": "unknown",
    }

    @staticmethod
    def _normalize_table_structure(attributes: dict[str, object]) -> dict[str, object] | None:
        """Expose a common cell grid without inventing header semantics."""
        source_structure = attributes.get("table_structure")
        if isinstance(source_structure, dict):
            native_cells = source_structure.get("cells")
            if isinstance(native_cells, list):
                placed_cells: dict[int, list[dict[str, object]]] = {}
                row_count = 0
                column_count = 0
                header_rows: set[int] = set()
                has_header_flags = False
                for native_cell in native_cells:
                    if not isinstance(native_cell, dict):
                        continue
                    row_index = native_cell.get(
                        "start_row", native_cell.get("row_index")
                    )
                    column_index = native_cell.get(
                        "start_column",
                        native_cell.get("start_col", native_cell.get("column_index")),
                    )
                    if not isinstance(row_index, int) or not isinstance(column_index, int):
                        continue
                    row_span = native_cell.get("row_span")
                    column_span = native_cell.get(
                        "column_span", native_cell.get("col_span")
                    )
                    row_span = row_span if isinstance(row_span, int) and row_span > 0 else 1
                    column_span = (
                        column_span
                        if isinstance(column_span, int) and column_span > 0
                        else 1
                    )
                    is_column_header = native_cell.get(
                        "is_column_header", native_cell.get("column_header")
                    )
                    is_row_header = native_cell.get(
                        "is_row_header", native_cell.get("row_header")
                    )
                    if is_column_header is not None or is_row_header is not None:
                        has_header_flags = True
                    if is_column_header is True:
                        header_rows.add(row_index)
                    normalized_cell: dict[str, object] = {
                        "text": "" if native_cell.get("text") is None else str(native_cell["text"]),
                        "row_index": row_index,
                        "column_index": column_index,
                        "row_span": row_span,
                        "column_span": column_span,
                        "is_column_header": is_column_header,
                        "is_row_header": is_row_header,
                        "is_row_section": native_cell.get("is_row_section"),
                    }
                    for key in ("bounding_box", "coordinate_origin", "end_row", "end_column"):
                        if key in native_cell:
                            normalized_cell[key] = native_cell[key]
                    placed_cells.setdefault(row_index, []).append(normalized_cell)
                    row_count = max(row_count, row_index + row_span)
                    column_count = max(column_count, column_index + column_span)

                if placed_cells:
                    rows = [
                        {
                            "row_index": row_index,
                            "cells": sorted(
                                cells, key=lambda cell: int(cell["column_index"])
                            ),
                        }
                        for row_index, cells in sorted(placed_cells.items())
                    ]
                    return {
                        "schema_version": 1,
                        "row_count": row_count,
                        "column_count": column_count,
                        "header_row_index": (
                            next(iter(header_rows)) if len(header_rows) == 1 else None
                        ),
                        "header_semantics": (
                            "explicit_cell_flags" if has_header_flags else "unspecified"
                        ),
                        "rows": rows,
                        "markdown": source_structure.get("markdown"),
                    }

        raw_rows = attributes.get("rows")
        headers = attributes.get("headers")
        values = attributes.get("values")
        if isinstance(headers, list) and isinstance(values, list):
            raw_rows = [headers, values]
            header_row_index: int | None = 0
        else:
            header_row_index = None
        if not isinstance(raw_rows, list):
            return None

        rows: list[dict[str, object]] = []
        column_count = 0
        for row_index, raw_row in enumerate(raw_rows):
            if not isinstance(raw_row, (list, tuple)):
                continue
            cells: list[dict[str, object]] = []
            for column_index, value in enumerate(raw_row):
                cells.append({
                    "text": "" if value is None else str(value),
                    "row_index": row_index,
                    "column_index": column_index,
                    "row_span": 1,
                    "column_span": 1,
                    "is_column_header": (
                        row_index == header_row_index
                        if header_row_index is not None
                        else None
                    ),
                    "is_row_header": None,
                    "is_row_section": None,
                })
            column_count = max(column_count, len(cells))
            rows.append({"row_index": row_index, "cells": cells})
        if not rows:
            return None
        return {
            "schema_version": 1,
            "row_count": len(rows),
            "column_count": column_count,
            "header_row_index": header_row_index,
            "rows": rows,
            "header_semantics": (
                "source_columns" if header_row_index is not None else "unspecified"
            ),
        }

    def interpret(self, context: DocumentContext) -> tuple[ContentRecord, ...]:
        """Group explicitly related blocks while retaining complete source provenance."""
        blocks = sorted(context.blocks, key=lambda item: item.sequence)
        blocks_by_id = {block.block_id: block for block in blocks}
        parent = {block.block_id: block.block_id for block in blocks}

        def find(block_id: str) -> str:
            while parent[block_id] != block_id:
                parent[block_id] = parent[parent[block_id]]
                block_id = parent[block_id]
            return block_id

        def union(left: str, right: str) -> None:
            left_root = find(left)
            right_root = find(right)
            if left_root != right_root:
                parent[right_root] = left_root

        for block in blocks:
            linked_ids = (
                block.related_block_ids
                + block.caption_block_ids
                + block.reference_block_ids
                + block.footnote_block_ids
                + block.child_block_ids
                + ((block.parent_block_id,) if block.parent_block_id else ())
            )
            for linked_id in linked_ids:
                if linked_id in blocks_by_id:
                    union(block.block_id, linked_id)

        components: dict[str, list[ContentBlock]] = {}
        for block in blocks:
            components.setdefault(find(block.block_id), []).append(block)

        records: list[ContentRecord] = []
        section_stack: list[dict[str, object]] = []
        root_title_block_id: str | None = None
        for component in sorted(components.values(), key=lambda items: items[0].sequence):
            component_ids = {block.block_id for block in component}
            relationships = tuple(
                dict.fromkeys(
                    linked_id
                    for block in component
                    for linked_id in (
                        block.related_block_ids
                        + block.caption_block_ids
                        + block.reference_block_ids
                        + block.footnote_block_ids
                        + block.child_block_ids
                        + ((block.parent_block_id,) if block.parent_block_id else ())
                    )
                    if linked_id not in component_ids
                )
            )
            known_ids = set(blocks_by_id)
            unresolved = tuple(item for item in relationships if item not in known_ids)
            observations = [
                observation.confidence
                for block in component
                for observation in block.text_observations
                if observation.confidence is not None
            ]
            confidence = sum(observations) / len(observations) if observations else None
            kinds = tuple(dict.fromkeys(block.kind for block in component))
            semantic_roles = tuple(dict.fromkeys(
                role
                for block in component
                if block.attributes
                for role in (
                    str(block.attributes.get("semantic_role") or "").strip().lower(),
                    self._SOURCE_ROLE_MAP.get(
                        str(block.attributes.get("docling_label") or "").strip().lower(),
                        "",
                    ),
                )
                if role
            ))
            record_type = (
                self._RECORD_TYPES[kinds[0]]
                if len(component) == 1
                else "composite_group"
            )
            requires_review = any(
                block.kind in {"visual", "composite", "unknown"}
                for block in component
            ) or bool(unresolved)
            heading_block = next(
                (
                    block for block in component
                    if any(role in {"title", "heading"} for role in semantic_roles)
                ),
                None,
            )
            if heading_block is not None:
                heading_role = next(
                    (
                        role for role in semantic_roles
                        if role in {"title", "heading"}
                    ),
                    "heading",
                )
                if heading_role == "title":
                    section_stack.clear()
                    root_title_block_id = heading_block.block_id
                    level = 1
                else:
                    explicit_level = (
                        heading_block.attributes.get("heading_level")
                        if heading_block.attributes
                        else None
                    )
                    level = (
                        explicit_level
                        if isinstance(explicit_level, int) and explicit_level > 0
                        else 1
                    )
                    while (
                        section_stack
                        and section_stack[-1]["block_id"] != root_title_block_id
                        and int(section_stack[-1]["level"]) >= level
                    ):
                        section_stack.pop()
                heading_text = (heading_block.text or "").strip()
                if heading_text:
                    section_stack.append({
                        "block_id": heading_block.block_id,
                        "title": heading_text,
                        "level": level,
                    })
            member_blocks: list[dict[str, object]] = []
            interpreted_tables: list[dict[str, object]] = []
            for block in component:
                block_attributes = dict(block.attributes or {})
                if block.kind == "table":
                    source_table_structure = block_attributes.get("table_structure")
                    table_structure = self._normalize_table_structure(
                        {"table_structure": source_table_structure}
                        if isinstance(source_table_structure, dict)
                        else block_attributes
                    )
                    if table_structure is not None:
                        if isinstance(source_table_structure, dict):
                            block_attributes["table_structure"] = source_table_structure
                        else:
                            block_attributes["table_structure"] = table_structure
                        interpreted_tables.append({
                            "block_id": block.block_id,
                            "source": {
                                "page_number": block.source.page_number,
                                "sheet_name": block.source.sheet_name,
                                "source_region": block.source.source_region,
                            },
                            **table_structure,
                        })
                member_blocks.append({
                    "block_id": block.block_id,
                    "kind": block.kind,
                    "text": block.text,
                    "asset_id": block.asset_id,
                    "attributes": block_attributes,
                })
            attributes: dict[str, object] = {"member_blocks": member_blocks}
            if interpreted_tables:
                attributes["tables"] = interpreted_tables
            if unresolved:
                attributes["unresolved_relationship_ids"] = list(unresolved)
            if section_stack:
                attributes["section_context"] = [dict(item) for item in section_stack]
            records.append(
                ContentRecord(
                    record_id=(
                        f"content:{component[0].block_id}"
                        if len(component) == 1
                        else "content-group:" + "+".join(
                            sorted(component_ids)
                        )
                    ),
                    record_type=record_type,
                    block_ids=tuple(block.block_id for block in component),
                    source_locations=tuple(block.source for block in component),
                    confidence=confidence,
                    requires_human_review=requires_review,
                    relationships=relationships,
                    semantic_roles=semantic_roles,
                    attributes=attributes,
                )
            )
        return tuple(records)


class DocumentIntelligenceManager:
    """Coordinate extraction, optional OCR, context preservation, and processing decisions."""

    def __init__(
        self,
        extraction_service: DocumentIntelligence | None = None,
        processing_manager: ContextualProcessingManager | None = None,
        ocr_manager: OCRManager | None = None,
        vision_manager: VisualUnderstandingManager | None = None,
    ) -> None:
        self.extraction_service = extraction_service or DocumentIntelligence()
        self.processing_manager = processing_manager or ContextualProcessingManager()
        self.ocr_manager = ocr_manager
        self.vision_manager = vision_manager

    def analyze(
        self,
        source_path: str,
        progress_callback: Callable[[dict[str, object]], bool | None] | None = None,
        checkpoint_path: str | Path | None = None,
    ) -> DocumentAnalysis:
        """Analyze a document and report only genuine processing boundaries.

        Docling progress events are forwarded as page, phase, and enrichment updates.
        Docling conversion itself is not cancellable; stop is honored at the next safe boundary.
        """
        def report(stage: str, completed: int | None = None, total: int | None = None,
                   detail: str | None = None) -> bool:
            if progress_callback is None:
                return True
            event: dict[str, object] = {"stage": stage}
            if completed is not None:
                event["completed"] = completed
            if total is not None:
                event["total"] = total
            if detail:
                event["detail"] = detail
            return progress_callback(event) is not False

        checkpoint = (
            load_checkpoint(checkpoint_path, source_path)
            if checkpoint_path is not None
            else None
        )
        completed_ocr_ids = set(
            checkpoint.get("completed_ocr_block_ids", ()) if checkpoint else ()
        )
        if checkpoint is not None:
            extraction = extraction_from_dict(checkpoint["extraction"])
            report("checkpoint_restored", 1, 1, "Resuming from saved extraction.")
        else:
            report("document_extraction", detail="Starting document conversion; waiting for Docling initialization.")
            def extraction_progress(event: dict[str, object]) -> bool:
                return report(
                    str(event.get("stage", "document_extraction")),
                    event.get("completed") if isinstance(event.get("completed"), int) else None,
                    event.get("total") if isinstance(event.get("total"), int) else None,
                    str(event["detail"]) if event.get("detail") else None,
                )
            extraction = self.extraction_service.extract(
                source_path, progress_callback=extraction_progress
            )
            if checkpoint_path is not None:
                save_checkpoint(checkpoint_path, source_path, extraction.to_dict())
        stopped = not report("document_extraction_complete", 1, 1)
        if not stopped and self.ocr_manager is not None:
            extraction, stopped = self._attach_image_observations(
                extraction, report, checkpoint_path, source_path, completed_ocr_ids
            )
        if stopped:
            extraction = replace(
                extraction,
                warnings=tuple(extraction.warnings) + (
                    "Stopped at a safe boundary. Completed work is retained; unfinished work is not marked complete.",
                ),
            )

        visual_observations: list[dict[str, object]] = []
        if not stopped and self.vision_manager is not None:
            visual_blocks = [
                block for block in extraction.blocks
                if block.kind in {"image", "visual", "composite"}
            ]
            total_visuals = len(visual_blocks)
            if not report(
                "visual_understanding", 0, total_visuals,
                "Starting optional local visual analysis; original image assets remain unchanged.",
            ):
                stopped = True
            else:
                visual_warnings = list(extraction.warnings)
                for completed, block in enumerate(visual_blocks, start=1):
                    try:
                        observation = self.vision_manager.understand_block(
                            block, extraction.images
                        )
                        visual_observations.append(observation.to_dict())
                        detail = (
                            f"Block {block.block_id}: visual representation classified as "
                            f"{observation.representation.value}."
                        )
                        stage = "visual_understanding_completed"
                    except (ExtractionError, OSError, ValueError) as exc:
                        visual_warnings.append(
                            f"Visual understanding could not process block "
                            f"'{block.block_id}': {exc}"
                        )
                        detail = (
                            f"Block {block.block_id}: {type(exc).__name__}: {exc}. "
                            "The original visual was retained."
                        )
                        stage = "visual_understanding_failed"
                    if not report(stage, completed, total_visuals, detail):
                        stopped = True
                        break
                extraction = replace(extraction, warnings=tuple(visual_warnings))

        context = DocumentContext(
            metadata=extraction.metadata,
            blocks=extraction.blocks,
            native_document=extraction.native_document,
            warnings=extraction.warnings,
        )
        plan = self.processing_manager.create_plan(context)
        records = ContentInterpreter().interpret(context)
        return DocumentAnalysis(
            extraction=extraction,
            context=context,
            processing_plan=plan,
            records=records,
            visual_observations=tuple(visual_observations),
        )

    def _attach_image_observations(
        self,
        extraction: ExtractionResult,
        report: Callable[[str, int | None, int | None, str | None], bool],
        checkpoint_path: str | Path | None,
        source_path: str,
        completed_ocr_ids: set[str],
    ) -> tuple[ExtractionResult, bool]:
        ocr_manager = self.ocr_manager
        if ocr_manager is None:
            return extraction, False

        assets = {
            str(asset.get("id")): asset
            for asset in extraction.images
            if asset.get("id") is not None
        }
        warnings = list(extraction.warnings)
        updated_blocks: list[ContentBlock] = []
        work_items = [
            (index, block)
            for index, block in enumerate(extraction.blocks)
            if block.kind in {"image", "visual", "composite"}
            and isinstance((assets.get(block.asset_id or "") or {}).get("data_base64"), str)
            and bool((assets.get(block.asset_id or "") or {}).get("data_base64"))
        ]
        total = len(work_items)
        work_indexes = {item[0] for item in work_items}
        completed = len(completed_ocr_ids.intersection(
            block.block_id for _, block in work_items
        ))
        if not report("ocr", completed, total, "Continuing OCR from checkpoint"):
            return extraction, True
        stopped = False
        with TemporaryDirectory(prefix="docintel-ocr-") as temporary_directory:
            temporary_root = Path(temporary_directory)
            for index, block in enumerate(extraction.blocks):
                if block.kind not in {"image", "visual", "composite"}:
                    updated_blocks.append(block)
                    continue
                if block.block_id in completed_ocr_ids:
                    updated_blocks.append(block)
                    if not report(
                        "ocr_block_skipped", completed, total,
                        f"Block {block.block_id}: OCR skipped because this block is already complete in the checkpoint.",
                    ):
                        stopped = True
                        break
                    continue
                asset = assets.get(block.asset_id or "")
                encoded = asset.get("data_base64") if asset else None
                if index not in work_indexes or not isinstance(encoded, str) or not encoded:
                    updated_blocks.append(block)
                    if not report(
                        "ocr_block_skipped", completed, total,
                        f"Block {block.block_id}: OCR was not attempted because no embedded image bytes were available.",
                    ):
                        stopped = True
                        break
                    continue

                mime_type = str(asset.get("mime_type") or "image/png").lower()
                suffix = ".jpg" if "jpeg" in mime_type or "jpg" in mime_type else ".png"
                image_path = temporary_root / f"image-{index}{suffix}"
                engine_name = getattr(ocr_manager.engine, "name", type(ocr_manager.engine).__name__)
                ocr_succeeded = False
                try:
                    image_path.write_bytes(base64.b64decode(encoded, validate=True))
                except (OSError, ValueError) as exc:
                    warnings.append(
                        f"OCR input could not be prepared for visual asset '{block.asset_id}': {exc}"
                    )
                    updated_blocks.append(block)
                    report(
                        "ocr_input_preparation_failed", completed + 1, total,
                        f"Block {block.block_id}: image bytes could not be decoded or written; "
                        f"{type(exc).__name__}: {exc}. The OCR engine was not invoked.",
                    )
                else:
                    if not report(
                        "ocr_attempt_starting", completed, total,
                        f"Block {block.block_id}: image input is ready; preparing to invoke {engine_name}.",
                    ):
                        updated_blocks.append(block)
                        stopped = True
                        break
                    try:
                        enriched, ocr_result = ocr_manager.recognize_block(block, image_path)
                        updated_blocks.append(enriched)
                        ocr_succeeded = True
                        report(
                            "ocr_attempt_completed", completed + 1, total,
                            f"Block {block.block_id}: {ocr_result.engine} returned {len(ocr_result.observations)} text observation(s).",
                        )
                    except (ExtractionError, OSError, ValueError) as exc:
                        warnings.append(
                            f"OCR could not process visual asset '{block.asset_id}': {exc}"
                        )
                        updated_blocks.append(block)
                        report(
                            "ocr_attempt_failed", completed + 1, total,
                            f"Block {block.block_id}: {type(exc).__name__}: {exc}",
                        )
                completed += 1
                if ocr_succeeded:
                    completed_ocr_ids.add(block.block_id)
                if checkpoint_path is not None:
                    current = replace(extraction, blocks=tuple(
                        updated_blocks + list(extraction.blocks[index + 1:])
                    ), warnings=tuple(warnings))
                    save_checkpoint(
                        checkpoint_path, source_path, current.to_dict(),
                        sorted(completed_ocr_ids),
                    )
                if not report("ocr", completed, total, block.block_id):
                    stopped = True
                    break

            if stopped:
                completed_ids = {item.block_id for item in updated_blocks}
                updated_blocks.extend(item for item in extraction.blocks if item.block_id not in completed_ids)

        return replace(
            extraction,
            blocks=tuple(updated_blocks),
            warnings=tuple(warnings),
        ), stopped
