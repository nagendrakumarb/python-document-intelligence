"""Docling-backed document conversion.

Docling is the default general-purpose conversion foundation. Its complete
native document export is retained alongside the stable package result so
normalization never becomes a lossy replacement for the source representation.
"""

from __future__ import annotations

from dataclasses import dataclass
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


class DoclingBackend:
    """Convert supported local documents with Docling."""

    def __init__(self, options: DoclingOptions | None = None, converter: Any = None) -> None:
        self.options = options or DoclingOptions()
        self._converter = converter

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
                PdfPipelineOptions,
                RapidOcrOptions,
                TesseractCliOcrOptions,
            )
            from docling.document_converter import DocumentConverter, PdfFormatOption
        except ImportError as exc:
            raise ImportError(
                "The default document backend requires Docling. Install it with "
                "pip install -e '.[docling]'."
            ) from exc

        pipeline_options = PdfPipelineOptions(
            do_table_structure=self.options.do_table_structure,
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
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
            }
        )
        return self._converter

    def extract(self, source_path: str | Path) -> Any:
        """Convert a local file into the shared result plus native Docling data."""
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

        conversion = self._get_converter().convert(str(path))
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

        for sequence, pair in enumerate(document.iterate_items()):
            item, level = pair
            label_value = getattr(getattr(item, "label", None), "value", None)
            label = str(label_value or getattr(item, "label", "unknown")).lower()
            item_text = getattr(item, "text", None)
            item_ref = str(getattr(item, "self_ref", f"item-{sequence}"))

            if label == "table":
                kind = "table"
                try:
                    tables.append({
                        "id": item_ref,
                        "markdown": item.export_to_markdown(document),
                    })
                except (AttributeError, TypeError, ValueError):
                    tables.append({"id": item_ref})
            elif label == "picture":
                kind = "image"
                images.append({"id": item_ref})
            elif isinstance(item_text, str):
                kind = "text"
                text_segments.append(
                    ExtractedText(text=item_text, page_number=_page_number(item))
                )
            else:
                kind = "visual"

            bbox, page_number = _provenance(item)
            blocks.append(
                ContentBlock(
                    block_id=item_ref,
                    sequence=sequence,
                    kind=kind,
                    source=SourceLocation(
                        page_number=page_number,
                        bounding_box=bbox,
                        coordinate_space="docling_page" if bbox else None,
                    ),
                    text=item_text if isinstance(item_text, str) else None,
                    attributes={"docling_label": label, "hierarchy_level": level},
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


def _provenance(item: Any) -> tuple[tuple[float, float, float, float] | None, int | None]:
    provenance = getattr(item, "prov", None) or ()
    if not provenance:
        return None, None
    first = provenance[0]
    page_number = getattr(first, "page_no", None)
    box = getattr(first, "bbox", None)
    if box is None:
        return None, page_number
    try:
        bbox = (float(box.l), float(box.t), float(box.r), float(box.b))
    except (AttributeError, TypeError, ValueError):
        bbox = None
    return bbox, page_number


def _page_number(item: Any) -> int | None:
    return _provenance(item)[1]
