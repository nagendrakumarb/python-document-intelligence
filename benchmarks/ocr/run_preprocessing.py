"""Run controlled EasyOCR preprocessing experiments on the fixed OCR corpus.

Each variant uses the same EasyOCR model, language configuration and source
images. Only preprocessing changes. The original generated images are never
modified; temporary processed images are removed after recognition.

Usage:
    python benchmarks/ocr/run_preprocessing.py --output-dir benchmarks/ocr/results/preprocessing
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import tempfile
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def _variants(preprocessing: Any) -> dict[str, Any | None]:
    """Return a fixed experiment matrix; baseline has no image transformation."""
    options = preprocessing.PreprocessingOptions
    return {
        "baseline": None,
        "auto_deskew": options(auto_deskew=True),
        "denoise": options(denoise=True),
        "contrast": options(enhance_contrast=True),
        "adaptive_threshold": options(threshold=True),
        "deskew_denoise_contrast": options(
            auto_deskew=True, denoise=True, enhance_contrast=True
        ),
    }


def run(output_dir: Path, languages: tuple[str, ...] = ("en",)) -> dict[str, Any]:
    """Execute all variants and write raw predictions, scores and metadata."""
    try:
        import cv2
    except ImportError as exc:
        raise ImportError(
            'Preprocessing experiments require OpenCV: pip install -e ".[opencv,ocr,images]"'
        ) from exc

    from docintel.image_preprocessing import ImagePreprocessor
    from docintel.ocr import EasyOCREngine

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    generator = _load_module("docintel_ocr_corpus_generator", HERE / "generate_corpus.py")
    scorer = _load_module("docintel_ocr_benchmark_scorer", HERE / "score.py")
    image_paths = {
        path.stem: path for path in generator.generate(HERE / "generated")
    }
    variants = _variants(__import__("docintel.image_preprocessing", fromlist=["PreprocessingOptions"]))
    engine = EasyOCREngine(languages=languages)
    preprocessor = ImagePreprocessor()
    output_dir.mkdir(parents=True, exist_ok=True)

    predictions_by_variant: dict[str, dict[str, str]] = {
        name: {} for name in variants
    }
    durations: dict[str, dict[str, float]] = {name: {} for name in variants}
    failures: dict[str, dict[str, str]] = {name: {} for name in variants}

    with tempfile.TemporaryDirectory(prefix="docintel-ocr-preprocess-") as temp_dir:
        temp_root = Path(temp_dir)
        for sample in manifest["samples"]:
            sample_id = sample["id"]
            source = image_paths[sample_id]
            for variant_name, settings in variants.items():
                started = time.perf_counter()
                try:
                    recognition_source = source
                    if settings is not None:
                        processed = preprocessor.process(source, settings)
                        recognition_source = temp_root / f"{sample_id}-{variant_name}.png"
                        if not cv2.imwrite(str(recognition_source), processed.image):
                            raise RuntimeError("OpenCV could not write the processed image")
                    observations = engine.recognize(recognition_source)
                    predictions_by_variant[variant_name][sample_id] = "\n".join(
                        observation.text for observation in observations
                    )
                    if not predictions_by_variant[variant_name][sample_id]:
                        failures[variant_name][sample_id] = "Engine returned no recognized text"
                except Exception as exc:
                    predictions_by_variant[variant_name][sample_id] = ""
                    failures[variant_name][sample_id] = f"{type(exc).__name__}: {exc}"
                durations[variant_name][sample_id] = time.perf_counter() - started

    reports: dict[str, Any] = {}
    for variant_name, predictions in predictions_by_variant.items():
        prediction_path = output_dir / f"{variant_name}.json"
        report_path = output_dir / f"{variant_name}-report.json"
        prediction_path.write_text(
            json.dumps(predictions, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        report = scorer.build_report(manifest, predictions)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        reports[variant_name] = {
            "cer": report["overall"]["cer"],
            "wer": report["overall"]["wer"],
            "prediction_file": str(prediction_path),
            "report_file": str(report_path),
        }

    metadata = {
        "experiment": "fixed EasyOCR preprocessing comparison",
        "corpus_name": manifest["corpus_name"],
        "corpus_version": manifest["version"],
        "engine": "EasyOCR",
        "languages": list(languages),
        "versions": {
            "python": platform.python_version(),
            "easyocr": _package_version("easyocr"),
            "torch": _package_version("torch"),
            "opencv": _package_version("opencv-python-headless") or _package_version("opencv-python"),
        },
        "platform": platform.platform(),
        "variants": {
            name: (None if settings is None else {
                field: getattr(settings, field)
                for field in settings.__dataclass_fields__
            })
            for name, settings in variants.items()
        },
        "sample_runtime_seconds": durations,
        "failures": failures,
        "results": reports,
        "interpretation": (
            "Only preprocessing varies. These synthetic-corpus results are not "
            "production accuracy claims; inspect per-sample reports and failures."
        ),
    }
    metadata_path = output_dir / "metadata.json"
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Completed preprocessing experiment; metadata={metadata_path}")
    for name, result in reports.items():
        print(f"{name}: CER={result['cer']:.4f}, WER={result['wer']:.4f}")
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--languages", nargs="+", default=["en"])
    args = parser.parse_args()
    run(args.output_dir, tuple(args.languages))


if __name__ == "__main__":
    main()
