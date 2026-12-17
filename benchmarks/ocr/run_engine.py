"""Run a selected OCR engine against the identical versioned benchmark corpus.

Examples:
    python benchmarks/ocr/run_engine.py docling --output /tmp/docling.json
    python benchmarks/ocr/run_engine.py easyocr --output /tmp/easyocr.json
"""

from __future__ import annotations

import argparse
import json
import platform
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def run(engine_name: str, output_path: Path, languages: tuple[str, ...] = ("en",)) -> dict[str, Any]:
    if engine_name not in {"docling", "easyocr"}:
        raise ValueError("engine must be 'docling' or 'easyocr'")

    import importlib.util

    generator_path = HERE / "generate_corpus.py"
    spec = importlib.util.spec_from_file_location("docintel_ocr_corpus_generator", generator_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load OCR corpus generator from {generator_path}")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    generate = generator.generate

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    image_dir = HERE / "generated"
    images = generate(image_dir)
    image_by_id = {path.stem: path for path in images}

    if engine_name == "docling":
        from docintel.docling_backend import DoclingBackend, DoclingOptions

        engine = DoclingBackend(
            DoclingOptions(do_ocr=True, ocr_engine="easyocr", languages=languages)
        )
    elif engine_name == "easyocr":
        from docintel.ocr import EasyOCREngine

        engine = EasyOCREngine(languages=languages)
    predictions: dict[str, str] = {}
    failures: dict[str, str] = {}
    durations: dict[str, float] = {}
    for sample in manifest["samples"]:
        sample_id = sample["id"]
        started = time.perf_counter()
        try:
            if engine_name == "docling":
                result = engine.extract(image_by_id[sample_id])
                predictions[sample_id] = result.full_text
                if not predictions[sample_id]:
                    failures[sample_id] = "Engine returned no recognized text"
            else:
                observations = engine.recognize(image_by_id[sample_id])
                predictions[sample_id] = "\n".join(item.text for item in observations)
                if not predictions[sample_id]:
                    failures[sample_id] = "Engine returned no recognized text"
        except Exception as exc:
            failures[sample_id] = f"{type(exc).__name__}: {exc}"
        durations[sample_id] = time.perf_counter() - started

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(predictions, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    metadata = {
        "corpus_name": manifest["corpus_name"],
        "corpus_version": manifest["version"],
        "engine": engine_name,
        "engine_configuration": (
            {"backend": "Docling", "ocr_engine": "EasyOCR", "languages": list(languages)}
            if engine_name == "docling"
            else {"backend": "EasyOCR", "languages": list(languages)}
        ),
        "versions": {
            "python": platform.python_version(),
            "docling": _package_version("docling"),
            "easyocr": _package_version("easyocr"),
            "torch": _package_version("torch"),
        },
        "platform": platform.platform(),
        "sample_runtime_seconds": durations,
        "failures": failures,
        "predictions_file": str(output_path),
    }
    metadata_path = output_path.with_suffix(output_path.suffix + ".metadata.json")
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"{engine_name}: {len(predictions) - len(failures)}/{len(manifest['samples'])} "
        f"samples completed; failures={len(failures)}; metadata={metadata_path}"
    )
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=("docling", "easyocr"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--languages", nargs="+", default=["en"])
    args = parser.parse_args()
    run(args.engine, args.output, tuple(args.languages))


if __name__ == "__main__":
    main()
