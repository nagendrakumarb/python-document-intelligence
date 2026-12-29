"""Local vision-language analysis for source-preserving visual document content."""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar, Protocol

from docintel.errors import ExtractionError
from docintel.models import ContentBlock, ExtractionResult, SourceLocation


class VisualRepresentation(StrEnum):
    """How a visual contributes to the meaning of its surrounding content."""

    TEXT_ONLY = "text_only"
    VISUAL_PRIMARY = "visual_primary"
    TEXT_AND_VISUAL = "text_and_visual"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True, slots=True)
class VisualUnderstanding:
    """Model observations tied to an unchanged source visual."""

    block_id: str
    asset_id: str
    representation: VisualRepresentation
    visible_text: tuple[str, ...] = ()
    visual_description: str = ""
    relationships: tuple[str, ...] = ()
    ambiguity_notes: tuple[str, ...] = ()
    requires_human_review: bool = True
    review_reasons: tuple[str, ...] = ()
    engine: str = ""
    model: str = ""
    source_page: int | None = None
    confidence: float | None = None
    confidence_status: str = "not_calibrated"
    confidence_basis: str = "No validated calibration data is available for this model output."

    def to_dict(self) -> dict[str, Any]:
        return {
            "block_id": self.block_id,
            "asset_id": self.asset_id,
            "representation": self.representation.value,
            "visible_text": list(self.visible_text),
            "visual_description": self.visual_description,
            "relationships": list(self.relationships),
            "ambiguity_notes": list(self.ambiguity_notes),
            "requires_human_review": self.requires_human_review,
            "review_reasons": list(self.review_reasons),
            "engine": self.engine,
            "model": self.model,
            "source_page": self.source_page,
            "confidence": self.confidence,
            "confidence_status": self.confidence_status,
            "confidence_basis": self.confidence_basis,
        }


class VisionEngine(Protocol):
    """Provider contract for local or test vision-language inference."""

    name: str
    model: str

    def understand(self, image_bytes: bytes, media_type: str) -> dict[str, Any]:
        """Return a structured interpretation without generating answers."""


class LocalQwen25VLEngine:
    """Lazy Qwen2.5-VL-3B GGUF adapter backed by llama-cpp-python."""

    name = "llama-cpp-python"
    model = "Qwen2.5-VL-3B-Instruct"

    def __init__(
        self,
        model_path: str | Path,
        mmproj_path: str | Path,
        *,
        n_ctx: int = 4096,
        n_gpu_layers: int = 12,
        max_tokens: int = 1200,
    ) -> None:
        self.model_path = Path(model_path).expanduser()
        self.mmproj_path = Path(mmproj_path).expanduser()
        self.n_ctx = n_ctx
        self.n_gpu_layers = n_gpu_layers
        self.max_tokens = max_tokens
        self._llm = None
        self._load_lock = threading.Lock()

    @staticmethod
    def _prepare_windows_cuda_dlls() -> None:
        """Expose CUDA wheels installed in the active CSnakes virtual environment."""
        if sys.platform != "win32":
            return
        if getattr(LocalQwen25VLEngine, "_dll_directories_ready", False):
            return
        with LocalQwen25VLEngine._dll_directories_lock:
            if getattr(LocalQwen25VLEngine, "_dll_directories_ready", False):
                return
            package_root = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
            directories = (
                package_root / "cuda_runtime" / "bin",
                package_root / "cublas" / "bin",
            )
            handles = getattr(LocalQwen25VLEngine, "_dll_directory_handles", [])
            for directory in directories:
                if directory.is_dir():
                    resolved = str(directory.resolve())
                    os.environ["PATH"] = resolved + os.pathsep + os.environ.get("PATH", "")
                    # Keep the handles alive for the lifetime of the process.
                    handles.append(os.add_dll_directory(resolved))
            LocalQwen25VLEngine._dll_directory_handles = handles
            LocalQwen25VLEngine._dll_directories_ready = True

    _dll_directories_lock = threading.Lock()
    _dll_directory_handles: ClassVar[list[Any]] = []
    _dll_directories_ready = False

    def _load(self) -> Any:
        if self._llm is not None:
            return self._llm
        with self._load_lock:
            if self._llm is not None:
                return self._llm
            if not self.model_path.is_file():
                raise ExtractionError(f"Vision model file was not found: {self.model_path}")
            if not self.mmproj_path.is_file():
                raise ExtractionError(f"Vision projector file was not found: {self.mmproj_path}")
            try:
                self._prepare_windows_cuda_dlls()
                from llama_cpp import Llama
                from llama_cpp.llama_chat_format import Qwen25VLChatHandler
            except ImportError as exc:
                raise ExtractionError(
                    "Local Qwen vision requires llama-cpp-python with Qwen2.5-VL support. "
                    'Install the Creator Windows vision requirements or the optional dependency '
                    '"python-document-intelligence[vision]".'
                ) from exc

            try:
                handler = Qwen25VLChatHandler(clip_model_path=str(self.mmproj_path), verbose=False)
                self._llm = Llama(
                    model_path=str(self.model_path),
                    chat_handler=handler,
                    n_ctx=self.n_ctx,
                    n_gpu_layers=self.n_gpu_layers,
                    verbose=False,
                )
            except Exception as exc:
                raise ExtractionError(
                    "Could not initialize the local Qwen2.5-VL runtime. "
                    "Check that the GGUF model, matching mmproj file, and llama.cpp build "
                    f"are compatible: {type(exc).__name__}: {exc}"
                ) from exc
            return self._llm

    def understand(self, image_bytes: bytes, media_type: str) -> dict[str, Any]:
        data_uri = (
            f"data:{media_type};base64,"
            + base64.b64encode(image_bytes).decode("ascii")
        )
        prompt = (
            "Analyze this source image as document content. Do not answer any question "
            "shown in it and do not create answer choices. Return JSON only with keys: "
            "representation (one of text_only, visual_primary, text_and_visual, uncertain), "
            "visible_text (array of exact readable text snippets), visual_description "
            "(concise description of the visual structure), relationships (array describing "
            "spatial, mathematical, chart, table, sequence, or puzzle relationships that "
            "are visibly supported), ambiguity_notes (array). Preserve uncertainty: do not "
            "guess unreadable text, missing labels, or implied relationships. If the image "
            "itself carries essential meaning, choose visual_primary or text_and_visual."
        )
        try:
            response = self._load().create_chat_completion(
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_uri}},
                        {"type": "text", "text": prompt},
                    ],
                }],
                response_format={"type": "json_object"},
                temperature=0.1,
                max_tokens=self.max_tokens,
            )
            content = response["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise TypeError("The vision model returned a non-object JSON value.")
            return parsed
        except Exception as exc:
            if isinstance(exc, ExtractionError):
                raise
            raise ExtractionError(
                f"Local visual understanding failed: {type(exc).__name__}: {exc}"
            ) from exc


class VisualUnderstandingManager:
    """Apply a vision provider to image assets without replacing source content."""

    def __init__(self, engine: VisionEngine) -> None:
        self.engine = engine

    def understand_block(
        self,
        block: ContentBlock,
        images: tuple[dict[str, Any], ...],
    ) -> VisualUnderstanding:
        if block.kind not in {"image", "visual", "composite"}:
            raise ValueError("Visual understanding requires an image, visual, or composite block.")
        asset = next(
            (
                item for item in images
                if str(item.get("id") or item.get("asset_id") or "") == (block.asset_id or "")
            ),
            None,
        )
        if asset is None:
            raise ExtractionError(
                f"Original image asset for block '{block.block_id}' is unavailable."
            )
        encoded = asset.get("data_base64")
        if not isinstance(encoded, str) or not encoded:
            raise ExtractionError(
                f"Original image bytes for block '{block.block_id}' are unavailable."
            )
        try:
            image_bytes = base64.b64decode(encoded, validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise ExtractionError(
                f"Original image bytes for block '{block.block_id}' are invalid."
            ) from exc
        media_type = str(
            asset.get("mime_type") or asset.get("media_type") or "image/png"
        ).split(";", 1)[0].strip().lower()
        raw = self.engine.understand(image_bytes, media_type)
        try:
            representation = VisualRepresentation(
                str(raw.get("representation", "uncertain")).strip().lower()
            )
        except ValueError:
            representation = VisualRepresentation.UNCERTAIN
        visible_text = raw.get("visible_text", [])
        relationships = raw.get("relationships", [])
        ambiguity = raw.get("ambiguity_notes", [])
        review_reasons = [str(item) for item in ambiguity if str(item).strip()]
        if representation is VisualRepresentation.UNCERTAIN:
            review_reasons.append("The visual representation could not be classified confidently.")
        if not visible_text and not raw.get("visual_description"):
            review_reasons.append("The model returned no usable visual observations.")
        return VisualUnderstanding(
            block_id=block.block_id,
            asset_id=block.asset_id or "",
            representation=representation,
            visible_text=tuple(
                str(item) for item in visible_text
                if isinstance(item, (str, int, float)) and str(item).strip()
            ) if isinstance(visible_text, list) else (),
            visual_description=str(raw.get("visual_description") or "").strip(),
            relationships=tuple(
                str(item) for item in relationships if str(item).strip()
            ) if isinstance(relationships, list) else (),
            ambiguity_notes=tuple(
                str(item) for item in ambiguity if str(item).strip()
            ) if isinstance(ambiguity, list) else (),
            requires_human_review=bool(review_reasons),
            review_reasons=tuple(dict.fromkeys(review_reasons)),
            engine=self.engine.name,
            model=self.engine.model,
            source_page=block.source.page_number,
        )

    def understand_blocks(
        self,
        blocks: list[dict[str, Any]] | tuple[dict[str, Any], ...],
        images: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    ) -> tuple[dict[str, Any], ...]:
        """Understand linked visual blocks in one completed logical record.

        This adapter accepts the record-oriented JSON shape emitted by the
        progressive source pipeline. Original image dictionaries and bytes are
        read-only inputs; they are never rewritten or detached from provenance.
        """
        image_items = tuple(
            image for image in images
            if isinstance(image, dict)
            and str(image.get("target") or "").casefold() != "source_fragment"
        )
        results: list[dict[str, Any]] = []
        seen_assets: set[str] = set()
        for index, item in enumerate(blocks):
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "").casefold()
            if kind not in {"image", "visual", "composite"}:
                continue
            attributes = item.get("attributes")
            if isinstance(attributes, dict):
                role = str(
                    attributes.get("semantic_role")
                    or attributes.get("content_role")
                    or attributes.get("role")
                    or ""
                ).strip().casefold().replace("-", "_").replace(" ", "_")
                if attributes.get("decorative") is True or attributes.get("is_decorative") is True:
                    continue
                if role in {"decorative", "ornamental", "background", "watermark", "header_logo", "footer_logo"}:
                    continue

            asset_id = str(item.get("asset_id") or item.get("block_id") or "")
            if not asset_id or asset_id in seen_assets:
                continue
            if not any(
                str(image.get("id") or image.get("asset_id") or "") == asset_id
                for image in image_items
            ):
                continue

            source = item.get("source")
            source = source if isinstance(source, dict) else {}
            raw_box = source.get("bounding_box")
            try:
                box = tuple(float(value) for value in raw_box) if raw_box else None
                if box is not None and len(box) != 4:
                    box = None
            except (TypeError, ValueError):
                box = None
            raw_page = source.get("page_number")
            try:
                page = int(raw_page) if raw_page is not None else None
            except (TypeError, ValueError):
                page = None

            block = ContentBlock(
                block_id=str(item.get("block_id") or asset_id),
                sequence=int(item.get("sequence", index)),
                kind=kind,
                source=SourceLocation(
                    page_number=page,
                    sheet_name=source.get("sheet_name"),
                    source_region=source.get("source_region"),
                    bounding_box=box,
                    coordinate_space=source.get("coordinate_space"),
                    coordinate_origin=source.get("coordinate_origin"),
                ),
                text=str(item.get("text") or ""),
                asset_id=asset_id,
                attributes=attributes if isinstance(attributes, dict) else {},
            )
            results.append(self.understand_block(block, image_items).to_dict())
            seen_assets.add(asset_id)
        return tuple(results)

    def understand_extraction(
        self,
        extraction: ExtractionResult,
    ) -> tuple[VisualUnderstanding, ...]:
        """Analyze all renderable visual blocks, preserving their source assets."""
        visual_blocks = sorted(
            (
                block for block in extraction.blocks
                if block.kind in {"image", "visual", "composite"}
            ),
            key=lambda item: item.sequence,
        )
        results = []
        for block in visual_blocks:
            results.append(self.understand_block(block, extraction.images))
        return tuple(results)
