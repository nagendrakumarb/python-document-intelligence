"""Docling-backed document conversion.

Docling is the default general-purpose conversion foundation. Its complete
native document export is retained alongside the stable package result so
normalization never becomes a lossy replacement for the source representation.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

# Common extensions mapped to Docling's documented input-format families.
# This list describes the package's advertised common formats, not every
# format that may be enabled by a particular Docling installation.
_DOCLING_EXTENSIONS = (
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls",
    ".odt", ".ods", ".odp", ".rtf", ".html", ".htm", ".md",
    ".markdown", ".csv", ".txt", ".xml", ".png", ".jpg", ".jpeg",
    ".tif", ".tiff", ".bmp", ".webp",
)


@dataclass(frozen=True, slots=True)
class DoclingOptions:
    """Options for the local Docling conversion pipeline."""

    do_ocr: bool | None = None
    ocr_engine: str | None = None
    languages: tuple[str, ...] = ("en",)
    do_table_structure: bool = True
    generate_picture_images: bool = True


class DoclingBackend:
    """Convert supported local documents with Docling."""

    def __init__(self, options: DoclingOptions | None = None, converter: Any = None) -> None:
        self.options = options or DoclingOptions()
        self._converter = converter
        self._ocr_configuration_reported = False

    @property
    def supported_extensions(self) -> tuple[str, ...]:
        return _DOCLING_EXTENSIONS

    def _get_converter(self) -> Any:
        if self._converter is not None:
            return self._converter
        try:
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import (
                EasyOcrOptions,
                PaginatedPipelineOptions,
                PdfPipelineOptions,
                RapidOcrOptions,
                TesseractCliOcrOptions,
            )
            from docling.document_converter import (
                DocumentConverter,
                PdfFormatOption,
                WordFormatOption,
            )
        except ImportError as exc:
            raise ImportError(
                "The default document backend requires Docling. Install it with "
                "pip install -e '.[docling]'."
            ) from exc

        pipeline_options = PdfPipelineOptions(
            do_table_structure=self.options.do_table_structure,
            generate_picture_images=self.options.generate_picture_images,
        )
        if self.options.do_ocr is not None:
            pipeline_options.do_ocr = self.options.do_ocr

        if self.options.ocr_engine:
            engine_options: dict[str, Any] = {
                "easyocr": EasyOcrOptions,
                "rapidocr": RapidOcrOptions,
                "tesseract": TesseractCliOcrOptions,
            }
            try:
                option_type = engine_options[self.options.ocr_engine.lower()]
            except KeyError as exc:
                raise ValueError(
                    "ocr_engine must be one of: easyocr, rapidocr, tesseract"
                ) from exc
            pipeline_options.ocr_options = option_type(lang=list(self.options.languages))

        self._converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options),
                InputFormat.DOCX: WordFormatOption(
                    pipeline_options=PaginatedPipelineOptions(
                        generate_picture_images=self.options.generate_picture_images
                    )
                ),
            }
        )
        return self._converter

    def extract(
        self,
        source_path: str | Path,
        progress_callback: Any = None,
        page_range: tuple[int, int] | None = None,
    ) -> Any:
        """Convert a local file or a bounded PDF page range.

        Docling page ranges are one-based and inclusive. Restricting a PDF
        conversion to a page range is the first source-unit primitive for the
        incremental pipeline; it avoids converting every page before work can
        begin. Non-PDF formats are rejected rather than silently processed as
        whole documents.
        """
        from docintel.models import (
            ContentBlock,
            DocumentMetadata,
            ExtractedText,
            ExtractionResult,
            SourceLocation,
            metadata_for,
        )

        path = Path(source_path).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"Source document does not exist: {path}")
        if not path.is_file():
            raise IsADirectoryError(f"Source path is not a file: {path}")

        def forward_progress(event: Any) -> None:
            if progress_callback is None:
                return
            name = type(event).__name__
            if name == "PageCompletedProgress":
                progress_callback({
                    "stage": "document_pages",
                    "completed": int(getattr(event, "completed_pages", 0)),
                    "total": int(getattr(event, "total_pages", 0)),
                    "detail": f"Page {getattr(event, 'page_no', '?')} completed"
                    + ("" if getattr(event, "success", True) else " with errors"),
                })
            elif name == "PhaseStartedProgress":
                phase = getattr(event, "phase", "processing")
                progress_callback({
                    "stage": f"docling_{getattr(phase, 'value', phase)}",
                    "detail": f"Docling: {getattr(phase, 'value', phase)}",
                })
            elif name == "EnrichmentProgress":
                label = str(getattr(event, "label", None) or getattr(event, "step", "Enrichment"))
                progress_callback({
                    "stage": "document_enrichment",
                    "completed": int(getattr(event, "completed_items", 0)),
                    "total": int(getattr(event, "total_items", 0)),
                    "detail": label,
                })
            elif name == "DocumentStartedProgress":
                progress_callback({
                    "stage": "document_extraction",
                    "detail": "Docling started document conversion",
                })
            elif name == "DocumentCompletedProgress":
                progress_callback({
                    "stage": "document_conversion_complete",
                    "detail": f"Docling conversion status: {getattr(getattr(event, 'status', None), 'value', getattr(event, 'status', 'complete'))}",
                })

        if page_range is not None:
            if path.suffix.lower() != ".pdf":
                raise ValueError("Page-range extraction is currently supported for PDF sources only.")
            start_page, end_page = page_range
            if start_page < 1 or end_page < start_page:
                raise ValueError("page_range must contain one-based inclusive pages with end >= start.")

        convert_options: dict[str, Any] = {
            "progress_callback": forward_progress if progress_callback is not None else None,
        }
        if page_range is not None:
            convert_options["page_range"] = page_range
        if (progress_callback is not None and path.suffix.lower() == ".pdf"
                and not self._ocr_configuration_reported):
            ocr_state = (
                "disabled" if self.options.do_ocr is False
                else "enabled" if self.options.do_ocr is True
                else "unspecified; Docling defaults apply"
            )
            engine_name = self.options.ocr_engine or "Docling default engine selection"
            progress_callback({
                "stage": "ocr_configuration",
                "detail": (
                    f"PDF OCR configuration: {ocr_state}; engine={engine_name}; "
                    f"languages={', '.join(self.options.languages)}. "
                    "This confirms configuration only: Docling's progress interface does not "
                    "expose per-page OCR invocation or no-text outcomes."
                ),
            })
            self._ocr_configuration_reported = True

        conversion = self._get_converter().convert(str(path), **convert_options)
        document = conversion.document
        if document is None:
            errors = tuple(str(error) for error in getattr(conversion, "errors", ()) if error)
            detail = "; ".join(errors) or "Docling did not produce a document."
            raise RuntimeError(f"Document conversion failed for '{path}': {detail}")

        native = document.export_to_dict()
        text_segments: list[ExtractedText] = []
        blocks: list[ContentBlock] = []
        tables: list[dict[str, Any]] = []
        images: list[dict[str, Any]] = []
        image_asset_ids: dict[str, str] = {}

        # Docling's iterate_items(traverse_pictures=True) traverses text
        # children inside pictures; it does not guarantee that top-level
        # PictureItems themselves are yielded. Read the authoritative
        # document.pictures collection as well, without duplicating any item.
        ordered_items = list(document.iterate_items(traverse_pictures=True))
        seen_refs = {
            str(getattr(item, "self_ref", ""))
            for item, _level in ordered_items
        }
        # Some importers (notably CSV) expose top-level tables through
        # document.tables without yielding them from iterate_items().
        for table in getattr(document, "tables", ()) or ():
            table_ref = str(getattr(table, "self_ref", ""))
            if table_ref and table_ref not in seen_refs:
                ordered_items.append((table, 0))
                seen_refs.add(table_ref)

        for picture in getattr(document, "pictures", ()) or ():
            picture_ref = str(getattr(picture, "self_ref", ""))
            if picture_ref and picture_ref not in seen_refs:
                ordered_items.append((picture, 0))
                seen_refs.add(picture_ref)

        for sequence, pair in enumerate(ordered_items):
            item, level = pair
            label_value = getattr(getattr(item, "label", None), "value", None)
            label = str(label_value or getattr(item, "label", "unknown")).lower()
            item_text = getattr(item, "text", None)
            item_ref = str(getattr(item, "self_ref", f"item-{sequence}"))

            if label == "table":
                kind = "table"
                tables.append(_table_payload(item, document, item_ref))
            elif label in {"picture", "chart"}:
                kind = "image"
                asset = _picture_asset(item, document, item_ref)
                images.append(asset)
                if asset.get("data_base64"):
                    image_asset_ids[item_ref] = item_ref
            elif isinstance(item_text, str):
                kind = "text"
                text_segments.append(
                    ExtractedText(text=item_text, page_number=_page_number(item))
                )
            else:
                kind = "visual"

            bbox, page_number, coordinate_origin = _provenance(item)
            blocks.append(
                ContentBlock(
                    block_id=item_ref,
                    sequence=sequence,
                    kind=kind,
                    source=SourceLocation(
                        page_number=page_number,
                        bounding_box=bbox,
                        coordinate_space="docling_page" if bbox else None,
                        coordinate_origin=coordinate_origin,
                    ),
                    text=item_text if isinstance(item_text, str) else None,
                    asset_id=image_asset_ids.get(item_ref),
                    related_block_ids=_related_refs(item),
                    parent_block_id=_single_ref(item, "parent"),
                    child_block_ids=_reference_ids(item, "children"),
                    caption_block_ids=_reference_ids(item, "captions"),
                    reference_block_ids=_reference_ids(item, "references"),
                    footnote_block_ids=_reference_ids(item, "footnotes"),
                    attributes={
                        "docling_label": label,
                        "hierarchy_level": level,
                        **(
                            {"table_structure": tables[-1]}
                            if label == "table"
                            else {}
                        ),
                    },
                )
            )

        warnings = tuple(
            str(error) for error in getattr(conversion, "errors", ()) if error
        )
        metadata: DocumentMetadata = metadata_for(path)
        return ExtractionResult(
            metadata=metadata,
            content_type=path.suffix.lower().lstrip(".") or "unknown",
            text=tuple(text_segments),
            tables=tuple(tables),
            images=tuple(images),
            warnings=warnings,
            engine="docling",
            blocks=tuple(blocks),
            native_document=native,
        )


    def extract_page(
        self,
        source_path: str | Path,
        page_number: int,
        progress_callback: Any = None,
    ) -> Any:
        """Extract one PDF page as a bounded source unit."""
        if page_number < 1:
            raise ValueError("page_number must be a one-based positive integer.")
        return self.extract(
            source_path,
            progress_callback=progress_callback,
            page_range=(page_number, page_number),
        )


def _table_payload(item: Any, document: Any, item_ref: str) -> dict[str, Any]:
    """Preserve table cells and their grid coordinates alongside Markdown."""
    payload: dict[str, Any] = {"id": item_ref, "markdown": None, "cells": []}
    try:
        payload["markdown"] = item.export_to_markdown(document)
    except (AttributeError, TypeError, ValueError):
        pass

    table_data = getattr(item, "data", None)
    for cell in getattr(table_data, "table_cells", ()) or ():
        cell_payload: dict[str, Any] = {
            "text": getattr(cell, "text", None),
            "row_span": getattr(cell, "row_span", None),
            "column_span": getattr(cell, "col_span", None),
            "start_row": getattr(cell, "start_row_offset_idx", None),
            "end_row": getattr(cell, "end_row_offset_idx", None),
            "start_column": getattr(cell, "start_col_offset_idx", None),
            "end_column": getattr(cell, "end_col_offset_idx", None),
            "is_column_header": getattr(cell, "column_header", None),
            "is_row_header": getattr(cell, "row_header", None),
            "is_row_section": getattr(cell, "row_section", None),
        }
        bbox = getattr(cell, "bbox", None)
        if bbox is not None:
            try:
                cell_payload["bounding_box"] = (
                    float(bbox.l), float(bbox.t), float(bbox.r), float(bbox.b)
                )
                origin = getattr(bbox, "coord_origin", None)
                origin = getattr(origin, "value", origin)
                if origin is not None:
                    cell_payload["coordinate_origin"] = str(origin)
            except (AttributeError, TypeError, ValueError):
                pass
        payload["cells"].append(cell_payload)

    return payload


def _picture_asset(item: Any, document: Any, item_ref: str) -> dict[str, Any]:
    """Extract a rendered picture when Docling has made its pixels available."""
    asset: dict[str, Any] = {"id": item_ref, "mime_type": None, "data_base64": None}
    get_image = getattr(item, "get_image", None)
    if not callable(get_image):
        return asset
    try:
        picture = get_image(document)
        if picture is None:
            return asset
        buffer = BytesIO()
        picture.save(buffer, format="PNG")
    except (AttributeError, OSError, TypeError, ValueError):
        return asset
    asset["mime_type"] = "image/png"
    asset["data_base64"] = base64.b64encode(buffer.getvalue()).decode("ascii")
    return asset


def _provenance(
    item: Any,
) -> tuple[tuple[float, float, float, float] | None, int | None, str | None]:
    provenance = getattr(item, "prov", None) or ()
    if not provenance:
        return None, None, None
    first = provenance[0]
    page_number = getattr(first, "page_no", None)
    box = getattr(first, "bbox", None)
    if box is None:
        return None, page_number, None
    try:
        bbox = (float(box.l), float(box.t), float(box.r), float(box.b))
    except (AttributeError, TypeError, ValueError):
        bbox = None
    origin = getattr(box, "coord_origin", None)
    coordinate_origin = getattr(origin, "value", origin)
    return bbox, page_number, str(coordinate_origin) if coordinate_origin is not None else None


def _page_number(item: Any) -> int | None:
    return _provenance(item)[1]


def _reference_id(reference: Any) -> str | None:
    """Return Docling's original reference pointer without resolving or guessing."""
    value = getattr(reference, "cref", None)
    if value is None:
        value = getattr(reference, "self_ref", None)
    return str(value) if value is not None else None


def _single_ref(item: Any, attribute: str) -> str | None:
    """Read one optional Docling reference such as a parent pointer."""
    return _reference_id(getattr(item, attribute, None))


def _reference_ids(item: Any, attribute: str) -> tuple[str, ...]:
    """Read an ordered collection of Docling reference pointers."""
    references = getattr(item, attribute, None) or ()
    return tuple(
        reference_id
        for reference in references
        if (reference_id := _reference_id(reference)) is not None
    )


def _related_refs(item: Any) -> tuple[str, ...]:
    """Collect explicit native relationships while retaining their typed fields."""
    references = (
        (_single_ref(item, "parent"),)
        + _reference_ids(item, "children")
        + _reference_ids(item, "captions")
        + _reference_ids(item, "references")
        + _reference_ids(item, "footnotes")
    )
    return tuple(dict.fromkeys(reference for reference in references if reference))
