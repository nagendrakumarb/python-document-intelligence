"""Validated, atomic checkpoint storage for resumable document processing."""

# ruff: noqa: I001

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from docintel.models import (
    ContentBlock,
    DocumentMetadata,
    ExtractedText,
    ExtractionResult,
    SourceLocation,
    TextObservation,
)


CHECKPOINT_VERSION = 1
CHUNK_SIZE = 1024 * 1024


def source_fingerprint(source_path: str | Path) -> dict[str, Any]:
    """Identify the exact source bytes; metadata alone is not sufficient."""
    path = Path(source_path).expanduser().resolve()
    stat = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return {
        "path": str(path),
        "size_bytes": stat.st_size,
        "modified_ns": stat.st_mtime_ns,
        "sha256": digest.hexdigest(),
    }


def save_checkpoint(
    checkpoint_path: str | Path,
    source_path: str | Path,
    extraction: dict[str, Any],
    completed_ocr_block_ids: list[str] | tuple[str, ...] = (),
) -> None:
    """Atomically persist extraction state and completed OCR work."""
    target = Path(checkpoint_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "checkpoint_version": CHECKPOINT_VERSION,
        "source": source_fingerprint(source_path),
        "extraction": extraction,
        "completed_ocr_block_ids": list(completed_ocr_block_ids),
    }
    temporary = target.with_name(target.name + ".tmp")
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def load_checkpoint(
    checkpoint_path: str | Path,
    source_path: str | Path,
) -> dict[str, Any] | None:
    """Load only a complete checkpoint belonging to the exact source file."""
    target = Path(checkpoint_path).expanduser().resolve()
    if not target.is_file():
        return None
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return None
        if payload.get("checkpoint_version") != CHECKPOINT_VERSION:
            return None
        if payload.get("source") != source_fingerprint(source_path):
            return None
        extraction = payload.get("extraction")
        completed = payload.get("completed_ocr_block_ids")
        if not isinstance(extraction, dict) or not isinstance(completed, list):
            return None
        if not all(isinstance(item, str) for item in completed):
            return None
        return payload
    except (OSError, ValueError, TypeError):
        return None



def extraction_from_dict(payload: dict[str, Any]) -> ExtractionResult:
    """Rebuild the typed extraction model from a validated checkpoint."""
    metadata = DocumentMetadata(**payload["metadata"])
    text = tuple(ExtractedText(**item) for item in payload.get("text", ()))
    blocks = []
    for item in payload.get("blocks", ()):
        block = dict(item)
        source = block.get("source") or {}
        if source.get("bounding_box") is not None:
            source["bounding_box"] = tuple(source["bounding_box"])
        block["source"] = SourceLocation(**source)
        block["text_observations"] = tuple(
            TextObservation(
                **{
                    **observation,
                    "bounding_box": (
                        tuple(observation["bounding_box"])
                        if observation.get("bounding_box") is not None
                        else None
                    ),
                }
            )
            for observation in block.get("text_observations", ())
        )
        for key in (
            "related_block_ids",
            "child_block_ids",
            "caption_block_ids",
            "reference_block_ids",
            "footnote_block_ids",
        ):
            block[key] = tuple(block.get(key, ()))
        blocks.append(ContentBlock(**block))
    return ExtractionResult(
        metadata=metadata,
        content_type=payload["content_type"],
        text=text,
        tables=tuple(payload.get("tables", ())),
        images=tuple(payload.get("images", ())),
        warnings=tuple(payload.get("warnings", ())),
        engine=payload.get("engine", "unknown"),
        blocks=tuple(blocks),
        native_document=payload.get("native_document"),
    )
