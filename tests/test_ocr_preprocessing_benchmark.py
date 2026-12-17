from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "benchmarks/ocr/run_preprocessing.py"
SPEC = importlib.util.spec_from_file_location("docintel_ocr_preprocessing_runner", MODULE_PATH)
if SPEC is None or SPEC.loader is None:
    raise ImportError(f"Cannot load preprocessing runner from {MODULE_PATH}")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_preprocessing_experiment_matrix_keeps_baseline_and_single_operations_separate():
    from docintel.image_preprocessing import PreprocessingOptions

    variants = MODULE._variants(
        type("PreprocessingModule", (), {"PreprocessingOptions": PreprocessingOptions})
    )

    assert tuple(variants) == (
        "baseline",
        "auto_deskew",
        "denoise",
        "contrast",
        "adaptive_threshold",
        "deskew_denoise_contrast",
    )
    assert variants["baseline"] is None
    assert variants["auto_deskew"] == PreprocessingOptions(auto_deskew=True)
    assert variants["denoise"] == PreprocessingOptions(denoise=True)
    assert variants["contrast"] == PreprocessingOptions(enhance_contrast=True)
    assert variants["adaptive_threshold"] == PreprocessingOptions(threshold=True)
