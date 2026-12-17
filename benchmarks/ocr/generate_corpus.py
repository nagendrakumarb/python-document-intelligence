"""Generate the versioned synthetic OCR benchmark images.

Usage:
    python benchmarks/ocr/generate_corpus.py
    python benchmarks/ocr/generate_corpus.py --output-dir /tmp/docintel-ocr
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
DEFAULT_OUTPUT = HERE / "generated"
WIDTH = 1400
HEIGHT = 220


def _base_image(text: str, foreground: int = 20, background: int = 255) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), (background, background, background))
    draw = ImageDraw.Draw(image)
    draw.text((45, 78), text, fill=(foreground, foreground, foreground), font=ImageFont.load_default(size=48))
    return image


def _apply_condition(sample_id: str, condition: str, text: str) -> Image.Image:
    if condition == "clean_print":
        return _base_image(text)
    if condition == "low_resolution":
        small = _base_image(text).resize((WIDTH // 3, HEIGHT // 3), Image.Resampling.BILINEAR)
        return small.resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
    if condition == "skew_rotation":
        return _base_image(text).rotate(4.0, resample=Image.Resampling.BICUBIC, expand=False, fillcolor="white")
    if condition == "low_contrast":
        return _base_image(text, foreground=145, background=205)
    if condition == "gaussian_like_noise":
        image = _base_image(text).convert("L")
        rng = random.Random(sample_id)
        pixels = list(image.getdata())
        noisy = [max(0, min(255, value + rng.randint(-22, 22))) for value in pixels]
        image.putdata(noisy)
        return image.convert("RGB")
    raise ValueError(f"Unsupported benchmark condition: {condition}")


def generate(output_dir: Path) -> list[Path]:
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    output_dir.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []
    for sample in manifest["samples"]:
        image = _apply_condition(sample["id"], sample["condition"], sample["expected_text"])
        target = output_dir / f'{sample["id"]}.png'
        image.save(target, format="PNG", optimize=False)
        generated.append(target)
    return generated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    paths = generate(args.output_dir)
    print(f"Generated {len(paths)} OCR benchmark images in {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
