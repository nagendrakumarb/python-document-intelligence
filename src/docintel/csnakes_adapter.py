"""Stable JSON bridge for direct in-process CSnakes consumers.

This is a thin access adapter over the public Python core. It does not start
an HTTP server and contains no document-processing implementation of its own.
"""

# ruff: noqa: I001

from __future__ import annotations

import json
import platform
from pathlib import Path
from dataclasses import asdict
from typing import Any

import docintel
from docintel.confidence import assess_ocr_observations
from docintel.errors import DocumentIntelligenceError
from docintel.manager import DocumentIntelligenceManager
from docintel.ocr import EasyOCREngine, OCRManager


BRIDGE_VERSION = "1"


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
        analysis = DocumentIntelligenceManager(
            ocr_manager=OCRManager(EasyOCREngine(languages=("en",)))
        ).analyze(source_path)
        result = analysis.extraction
        result_payload = result.to_dict()
        result_payload["full_text"] = result.full_text
        result_payload["processing_plan"] = asdict(analysis.processing_plan)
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

def extract_document_json_with_progress(
    source_path: str,
    progress_path: str,
    stop_path: str,
    checkpoint_path: str,
) -> str:
    """Run extraction while publishing truthful progress for a local .NET host.

    Progress is atomically replaced at real stage/item boundaries. The stop
    marker is checked at those boundaries; Docling's conversion itself remains
    non-interruptible and is explicitly reported as indeterminate.
    """
    progress_file = Path(progress_path)
    stop_file = Path(stop_path)

    def report(event: dict[str, object]) -> bool:
        temporary = progress_file.with_suffix(progress_file.suffix + ".tmp")
        temporary.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        temporary.replace(progress_file)
        return not stop_file.exists()

    try:
        analysis = DocumentIntelligenceManager(
            ocr_manager=OCRManager(EasyOCREngine(languages=("en",)))
        ).analyze(
            source_path,
            progress_callback=report,
            checkpoint_path=checkpoint_path,
        )
        result = analysis.extraction
        result_payload = result.to_dict()
        result_payload["full_text"] = result.full_text
        result_payload["processing_plan"] = asdict(analysis.processing_plan)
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

