"""Stable JSON bridge for direct in-process CSnakes consumers.

This is a thin access adapter over the public Python core. It does not start
an HTTP server and contains no document-processing implementation of its own.
"""

# ruff: noqa: I001

from __future__ import annotations

import asyncio
import json
import platform
import hashlib
import os
import sys
import threading
import traceback
import uuid
from pathlib import Path
from types import SimpleNamespace
from dataclasses import asdict
from typing import Any

import docintel
from docintel.confidence import assess_ocr_observations
from docintel.errors import DocumentIntelligenceError
from docintel.manager import DocumentIntelligenceManager
from docintel.ocr import EasyOCREngine, OCRManager
from docintel.vision import LocalQwen25VLEngine, VisualUnderstandingManager


BRIDGE_VERSION = "2"
PDF_RAW_DIAGNOSTIC_PROTOCOL = 1

# One model instance per configured path set. CSnakes calls the bridge from
# background .NET tasks; serialize inference while allowing record extraction
# and progress-file draining to continue on their own worker.
_VISION_MANAGER_LOCK = threading.Lock()
_VISION_INFERENCE_LOCK = threading.Lock()
_VISION_MANAGER: VisualUnderstandingManager | None = None
_VISION_MANAGER_CONFIG: tuple[str, str, int] | None = None


def _get_vision_manager() -> VisualUnderstandingManager | None:
    """Return the lazily initialized, process-wide local vision manager."""
    global _VISION_MANAGER, _VISION_MANAGER_CONFIG
    model_path = os.environ.get("DOCINTEL_VISION_MODEL_PATH", "").strip()
    mmproj_path = os.environ.get("DOCINTEL_VISION_MMPROJ_PATH", "").strip()
    if not model_path and not mmproj_path:
        return None
    if not model_path or not mmproj_path:
        raise ValueError(
            "Both DOCINTEL_VISION_MODEL_PATH and DOCINTEL_VISION_MMPROJ_PATH "
            "must be configured to enable local visual understanding."
        )
    try:
        gpu_layers = int(os.environ.get("DOCINTEL_VISION_GPU_LAYERS", "8"))
    except ValueError as exc:
        raise ValueError("DOCINTEL_VISION_GPU_LAYERS must be an integer.") from exc
    config = (
        str(Path(model_path).expanduser().resolve()),
        str(Path(mmproj_path).expanduser().resolve()),
        max(0, gpu_layers),
    )
    with _VISION_MANAGER_LOCK:
        if _VISION_MANAGER is None or _VISION_MANAGER_CONFIG != config:
            _VISION_MANAGER = VisualUnderstandingManager(
                LocalQwen25VLEngine(
                    model_path=config[0],
                    mmproj_path=config[1],
                    n_gpu_layers=config[2],
                )
            )
            _VISION_MANAGER_CONFIG = config
        return _VISION_MANAGER


def _enrich_question_record_with_vision(
    record: dict[str, Any],
    vision_manager: VisualUnderstandingManager | None,
) -> None:
    """Attach source-preserving visual observations without generating answers."""
    images = record.get("images")
    blocks = record.get("blocks")
    if not isinstance(images, list) or not images:
        return

    # A completed question record should normally carry linked block metadata.
    # Some image-only extraction adapters/checkpoints preserve the image asset
    # but omit that metadata. Reconstruct the minimal visual block from the
    # record-owned asset rather than silently skipping local vision.
    normalized_blocks = list(blocks) if isinstance(blocks, list) else []
    linked_asset_ids = {
        str(item.get("asset_id") or item.get("block_id") or "")
        for item in normalized_blocks
        if isinstance(item, dict)
    }
    for image in images:
        if not isinstance(image, dict):
            continue
        if str(image.get("target") or "").casefold() == "source_fragment":
            continue
        asset_id = str(image.get("id") or image.get("asset_id") or "")
        if not asset_id or asset_id in linked_asset_ids:
            continue
        normalized_blocks.append({
            "block_id": asset_id,
            "kind": "image",
            "asset_id": asset_id,
            "source": {
                "page_number": image.get("source_page"),
                "source_region": image.get("source_region"),
            },
            "attributes": {
                "semantic_role": "question_visual",
                "association_status": "record_image_fallback",
                "requires_human_review": True,
            },
        })
        linked_asset_ids.add(asset_id)
    record["blocks"] = normalized_blocks

    if vision_manager is None:
        record["visual_analysis_status"] = "not_configured"
        return
    try:
        observations = vision_manager.understand_blocks(
            normalized_blocks,
            images,
        )
        record["visual_observations"] = list(observations)
        if not observations:
            record["visual_analysis_status"] = "no_linked_visual_blocks"
            return

        # This is a record-level classification derived from the source record,
        # not a replacement for the model's per-image representation field.
        has_source_text = bool(str(record.get("text") or "").strip())
        record["visual_representation"] = (
            "text_and_visual" if has_source_text else "visual_primary"
        )
        record["visual_analysis_status"] = "completed"
        reasons = record.get("review_reasons")
        if not isinstance(reasons, list):
            reasons = []
        reasons.append(
            "AI visual observations are not verified answers; check them against the original source image."
        )
        for observation in observations:
            for reason in observation.get("review_reasons", []):
                if isinstance(reason, str) and reason.strip():
                    reasons.append(reason)
            visible_text = observation.get("visible_text", [])
            if isinstance(visible_text, list):
                readable = [str(item).strip() for item in visible_text if str(item).strip()]
                if readable:
                    reasons.append("AI-read visual text (verify against source): " + " | ".join(readable))
            description = str(observation.get("visual_description") or "").strip()
            if description:
                reasons.append("AI visual description (verify against source): " + description)
            relationships = observation.get("relationships", [])
            if isinstance(relationships, list):
                supported = [str(item).strip() for item in relationships if str(item).strip()]
                if supported:
                    reasons.append("AI-observed visual relationships (verify): " + " | ".join(supported))
        record["review_reasons"] = list(dict.fromkeys(reasons))
        record["requires_human_review"] = True
    except Exception as exc:  # noqa: BLE001 - optional model inference must not discard the source record
        # Do not lose an otherwise complete record or its original image bytes
        # because optional local inference failed or ran out of GPU memory.
        record["visual_analysis_status"] = "failed"
        record["visual_analysis_error"] = f"{type(exc).__name__}: {exc}"
        reasons = record.get("review_reasons")
        if not isinstance(reasons, list):
            reasons = []
        reasons.append("Local visual analysis failed; review the preserved original image manually.")
        record["review_reasons"] = list(dict.fromkeys(reasons))
        record["requires_human_review"] = True


def _create_document_manager() -> DocumentIntelligenceManager:
    """Build the local in-process pipeline from explicitly configured components."""
    vision_manager = _get_vision_manager()
    ocr_manager = OCRManager(EasyOCREngine(languages=("en",)))
    if vision_manager is None:
        # Keep the legacy constructor path stable for existing CSnakes callers
        # and lightweight adapters that only implement OCR.
        return DocumentIntelligenceManager(ocr_manager=ocr_manager)
    return DocumentIntelligenceManager(
        ocr_manager=ocr_manager,
        vision_manager=vision_manager,
    )


def get_capabilities_json() -> str:
    """Return the core version and advertised formats as JSON."""
    service = docintel.DocumentIntelligence()
    return json.dumps(
        {
            "bridge_version": BRIDGE_VERSION,
            "core_version": docintel.__version__,
            "python_version": platform.python_version(),
            "supported_extensions": list(service.supported_extensions),
        },
        ensure_ascii=False,
    )


def extract_document_json(source_path: str) -> str:
    """Extract one local document and return a stable JSON result envelope.

    Errors are represented as structured data so the .NET caller can display
    actionable messages without parsing Python exception text.
    """
    try:
        analysis = _create_document_manager().analyze(source_path)
        result = analysis.extraction
        result_payload = result.to_dict()
        result_payload["full_text"] = result.full_text
        result_payload["processing_plan"] = asdict(analysis.processing_plan)
        result_payload["visual_observations"] = list(getattr(analysis, "visual_observations", ()))
        result_payload["ocr_confidence_assessments"] = {
            block.block_id: [
                asdict(assessment)
                for assessment in assess_ocr_observations(block.text_observations)
            ]
            for block in result.blocks
            if block.text_observations
        }
        payload: dict[str, Any] = {
            "success": True,
            "bridge_version": BRIDGE_VERSION,
            "result": result_payload,
        }
    except (DocumentIntelligenceError, OSError, ValueError, ImportError) as exc:
        payload = {
            "success": False,
            "bridge_version": BRIDGE_VERSION,
            "error": {"type": type(exc).__name__, "message": str(exc)},
        }
    return json.dumps(payload, ensure_ascii=False)


class _StopRequested(Exception):
    """Internal signal used to stop progressive PDF work at a page boundary."""


def extract_questions_jsonl_with_progress(
    source_path: str,
    progress_path: str,
    stop_path: str,
    checkpoint_path: str,
) -> str:
    """Stream completed question records while later source units are processed."""
    from docintel.incremental import run_document_question_pipeline

    progress_file = Path(progress_path)
    stop_file = Path(stop_path)
    progress_file.parent.mkdir(parents=True, exist_ok=True)

    # Source extraction and lifecycle callbacks can run on different threads.
    # A large JSON line may require several underlying writes, so serialize
    # complete records under one lock to prevent interleaved JSONL.
    write_lock = threading.Lock()
    run_id = uuid.uuid4().hex

    def write_event(event: dict[str, Any]) -> None:
        event.setdefault("run_id", run_id)
        line = json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n"
        with write_lock, progress_file.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(line)
            stream.flush()

    from docintel import source_units

    def module_identity(module: Any) -> dict[str, Any]:
        location = Path(module.__file__).resolve()
        try:
            digest = hashlib.sha256(location.read_bytes()).hexdigest()
        except OSError:
            digest = None
        return {"path": str(location), "sha256": digest}

    runtime = {
        "adapter": module_identity(sys.modules[__name__]),
        "source_units": module_identity(source_units),
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "entry_point": "extract_questions_jsonl_with_progress",
    }

    def report(progress: dict[str, Any]) -> bool:
        # Preserve the exact Python event, including the unmodified page-level
        # extraction payload, before Creator performs any question interpretation.
        event = {"event": "progress", **progress}
        diagnostic = {
            "bridge_version": BRIDGE_VERSION,
            "run_id": run_id,
            "python_module": str(Path(__file__).resolve()),
            "package_root": str(Path(__file__).resolve().parent.parent),
            "runtime": runtime,
        }
        if progress.get("stage") == "source_unit_completed" and progress.get("page_number") is not None:
            raw_extraction = progress.get("raw_extraction")
            if not isinstance(raw_extraction, dict):
                diagnostic["raw_extraction_status"] = "missing"
                event["_diagnostic"] = diagnostic
                write_event(event)
                raise RuntimeError(
                    "PDF page extraction completed without raw_extraction; "
                    "refusing to report a successful diagnostic capture."
                )
            try:
                serialized = json.dumps(raw_extraction, ensure_ascii=False, allow_nan=False)
            except (TypeError, ValueError) as exc:
                diagnostic["raw_extraction_status"] = "serialization_failed"
                diagnostic["error"] = f"{type(exc).__name__}: {exc}"
                event.pop("raw_extraction", None)
                event["_diagnostic"] = diagnostic
                write_event(event)
                raise ValueError("PDF raw extraction could not be serialized") from exc
            diagnostic.update({
                "raw_extraction_status": "captured",
                "raw_extraction_json_characters": len(serialized),
                "raw_extraction_block_count": len(raw_extraction.get("blocks", [])),
                "raw_extraction_image_count": len(raw_extraction.get("images", [])),
                "raw_extraction_table_count": len(raw_extraction.get("tables", [])),
            })
        event["_diagnostic"] = diagnostic
        write_event(event)
        if stop_file.exists() and stop_limit is None:
            raise _StopRequested()
        return True

    def handle(task: Any) -> dict[str, Any]:
        record = {"record_id": task.record_id, **task.payload}
        if isinstance(record.get("images"), list) and record["images"]:
            try:
                vision_manager = _get_vision_manager()
                if vision_manager is None:
                    _enrich_question_record_with_vision(record, None)
                    write_event({
                        "event": "visual_understanding_skipped",
                        "record_id": task.record_id,
                        "ordinal": record.get("ordinal"),
                        "visual_asset_count": len(record["images"]),
                        "reason": "model_paths_not_configured",
                        "model_path_configured": bool(os.environ.get("DOCINTEL_VISION_MODEL_PATH", "").strip()),
                        "mmproj_path_configured": bool(os.environ.get("DOCINTEL_VISION_MMPROJ_PATH", "").strip()),
                    })
                else:
                    write_event({
                        "event": "visual_understanding_started",
                        "record_id": task.record_id,
                        "ordinal": record.get("ordinal"),
                        "visual_asset_count": len(record["images"]),
                    })
                    with _VISION_INFERENCE_LOCK:
                        _enrich_question_record_with_vision(record, vision_manager)
                    write_event({
                        "event": "visual_understanding_completed",
                        "record_id": task.record_id,
                        "status": record.get("visual_analysis_status"),
                        "observation_count": len(record.get("visual_observations", [])),
                    })
            except Exception as exc:  # noqa: BLE001 - surface native runtime failures as task events
                # Configuration and native-runtime errors are surfaced as explicit
                # Task Center events; original image bytes remain attached.
                record["visual_analysis_status"] = "failed"
                record["visual_analysis_error"] = f"{type(exc).__name__}: {exc}"
                record["requires_human_review"] = True
                reasons = record.get("review_reasons")
                if not isinstance(reasons, list):
                    reasons = []
                reasons.append("Local visual analysis failed; inspect the original image.")
                record["review_reasons"] = list(dict.fromkeys(reasons))
                write_event({
                    "event": "visual_understanding_failed",
                    "record_id": task.record_id,
                    "ordinal": record.get("ordinal"),
                    "error": record["visual_analysis_error"],
                })
        return record

    completed_this_run = [0]
    # A stop file may contain "record_limit=N" to request an exact number
    # of newly completed records. An empty/other stop marker retains the
    # legacy safe-source-unit stop behavior.
    stop_limit: int | None = None
    if stop_file.exists():
        marker_text = stop_file.read_text(encoding="utf-8").strip()
        if marker_text.startswith("record_limit="):
            try:
                stop_limit = max(1, int(marker_text.partition("=")[2]))
            except ValueError as exc:
                raise ValueError("Invalid record limit in stop marker.") from exc

    def publish(record: dict[str, Any]) -> None:
        completed_this_run[0] += 1
        write_event({"event": "record_completed", "record": record})
        # Publication occurs only after the record checkpoint is committed.
        # Raising here therefore stops at an exact, durable record boundary.
        if stop_limit is not None and completed_this_run[0] >= stop_limit:
            raise _StopRequested()

    try:
        from docintel.record_checkpoint import RecordCheckpointStore

        restored_checkpoint = RecordCheckpointStore(checkpoint_path, source_path)
        for restored_ordinal, saved in enumerate(restored_checkpoint.iter_records(), start=1):
            # A checkpoint restores extraction work, not visual inference.
            # Re-run the record-level enrichment hook for restored image records;
            # otherwise a previous run can make the next import appear complete
            # without ever invoking Qwen or emitting visual-understanding events.
            restored_record = handle(SimpleNamespace(
                record_id=saved["record_id"],
                payload=saved["payload"],
            ))
            # Older checkpoints may contain printed source labels (Q1, 4, 55)
            # instead of a stable UI sequence. Normalize only the display
            # ordinal; preserve the original source label in the raw payload.
            restored_record["ordinal"] = restored_ordinal
            write_event({
                "event": "record_completed",
                "record": restored_record,
                "restored": True,
            })

        asyncio.run(
            run_document_question_pipeline(
                source_path,
                checkpoint_path,
                handle,
                publish=publish,
                progress_callback=report,
                collect_results=False,
            )
        )
        completed_total = RecordCheckpointStore(checkpoint_path, source_path).completed_record_count
        return json.dumps(
            {
                "success": True,
                "bridge_version": BRIDGE_VERSION,
                "completed_this_run": completed_this_run[0],
                "completed_total": completed_total,
            },
            ensure_ascii=False,
        )
    except _StopRequested:
        return json.dumps(
            {
                "success": True,
                "bridge_version": BRIDGE_VERSION,
                "stopped": True,
                "message": "Stopped at a safe source-unit boundary; completed records are retained.",
            },
            ensure_ascii=False,
        )
    except (DocumentIntelligenceError, OSError, ValueError, ImportError, RuntimeError, TypeError) as exc:
        # Keep the full Python failure at the in-process bridge boundary.
        # A .NET caller otherwise receives only a short message and cannot
        # distinguish an ordering violation from an extraction/runtime fault.
        return json.dumps(
            {
                "success": False,
                "bridge_version": BRIDGE_VERSION,
                "error": {
                    "type": type(exc).__name__,
                    "message": str(exc),
                    "traceback": traceback.format_exc(),
                    "runtime": runtime,
                },
            },
            ensure_ascii=False,
        )

def extract_document_json_with_progress(
    source_path: str,
    progress_path: str,
    stop_path: str,
    checkpoint_path: str,
) -> str:
    """Run extraction and append every truthful progress event for a local .NET host.

    Each event is written as one flushed JSONL record so a polling consumer
    cannot miss intermediate page or OCR updates. The stop marker is checked
    at real processing boundaries; Docling conversion itself is non-interruptible.
    """
    progress_file = Path(progress_path)
    stop_file = Path(stop_path)

    progress_file.parent.mkdir(parents=True, exist_ok=True)

    def report(event: dict[str, object]) -> bool:
        # Append-only JSON Lines: preserve every event even when several
        # Docling callbacks arrive between two .NET polling intervals.
        with progress_file.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
            stream.flush()
        return not stop_file.exists()

    try:
        analysis = _create_document_manager().analyze(
            source_path,
            progress_callback=report,
            checkpoint_path=checkpoint_path,
        )
        result = analysis.extraction
        result_payload = result.to_dict()
        result_payload["full_text"] = result.full_text
        result_payload["processing_plan"] = asdict(analysis.processing_plan)
        result_payload["visual_observations"] = list(getattr(analysis, "visual_observations", ()))
        result_payload["ocr_confidence_assessments"] = {
            block.block_id: [
                asdict(assessment)
                for assessment in assess_ocr_observations(block.text_observations)
            ]
            for block in result.blocks
            if block.text_observations
        }
        return json.dumps(
            {"success": True, "bridge_version": BRIDGE_VERSION, "result": result_payload},
            ensure_ascii=False,
        )
    except (DocumentIntelligenceError, OSError, ValueError, ImportError) as exc:
        return json.dumps(
            {
                "success": False,
                "bridge_version": BRIDGE_VERSION,
                "error": {"type": type(exc).__name__, "message": str(exc)},
            },
            ensure_ascii=False,
        )

