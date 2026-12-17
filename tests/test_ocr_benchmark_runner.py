from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "benchmarks/ocr/run_engine.py"
SPEC = importlib.util.spec_from_file_location("docintel_ocr_engine_runner", MODULE_PATH)
if SPEC is None or SPEC.loader is None:
    raise ImportError(f"Cannot load OCR engine runner from {MODULE_PATH}")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_engine_runner_rejects_unknown_engine_before_loading_optional_engines(tmp_path: Path):
    try:
        MODULE.run("unknown", tmp_path / "predictions.json")
    except ValueError as exc:
        assert "engine must be" in str(exc)
    else:
        raise AssertionError("Unknown engine must be rejected")
