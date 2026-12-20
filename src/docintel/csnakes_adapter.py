"""Stable JSON bridge for direct in-process CSnakes consumers.

This is a thin access adapter over the public Python core. It does not start
an HTTP server and contains no document-processing implementation of its own.
"""

# ruff: noqa: I001

from __future__ import annotations

import json
import platform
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
