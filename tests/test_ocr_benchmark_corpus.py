import importlib.util
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
GENERATOR_PATH = ROOT / "benchmarks/ocr/generate_corpus.py"
SPEC = importlib.util.spec_from_file_location("docintel_ocr_corpus_generator", GENERATOR_PATH)
if SPEC is None or SPEC.loader is None:
    raise ImportError(f"Cannot load OCR corpus generator from {GENERATOR_PATH}")
GENERATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GENERATOR)
generate = GENERATOR.generate


def test_ocr_benchmark_manifest_has_unique_samples_and_ground_truth():
    manifest = json.loads((ROOT / "benchmarks/ocr/manifest.json").read_text(encoding="utf-8"))
    samples = manifest["samples"]

    assert manifest["version"] == "1.0.0"
    assert len(samples) >= 5
    assert len({sample["id"] for sample in samples}) == len(samples)
    assert all(sample["expected_text"].strip() for sample in samples)
    assert all(sample["condition"] for sample in samples)


def test_ocr_benchmark_corpus_generates_all_manifest_images(tmp_path: Path):
    manifest = json.loads((ROOT / "benchmarks/ocr/manifest.json").read_text(encoding="utf-8"))

    generated = generate(tmp_path)

    assert len(generated) == len(manifest["samples"])
    assert {path.stem for path in generated} == {sample["id"] for sample in manifest["samples"]}
    for path in generated:
        with Image.open(path) as image:
            assert image.format == "PNG"
            assert image.width > 0
            assert image.height > 0
