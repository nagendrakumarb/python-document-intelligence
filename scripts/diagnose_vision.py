"""Run a real local Qwen2.5-VL inference diagnostic on this machine.

Example:
    python scripts/diagnose_vision.py --model path/to/model.gguf \
        --mmproj path/to/mmproj.gguf --image path/to/test-image.png
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from docintel.vision import LocalQwen25VLEngine  # noqa: E402


def _nvidia_smi() -> str | None:
    try:
        result = subprocess.run(
            ["nvidia-smi"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else result.stderr.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path, help="Qwen GGUF model path")
    parser.add_argument("--mmproj", required=True, type=Path, help="Matching vision projector path")
    parser.add_argument("--image", required=True, type=Path, help="Local image used for inference")
    parser.add_argument("--gpu-layers", type=int, default=12)
    parser.add_argument("--context", type=int, default=4096)
    args = parser.parse_args()

    for label, path in (("model", args.model), ("mmproj", args.mmproj), ("image", args.image)):
        if not path.is_file():
            parser.error(f"{label} file does not exist: {path}")

    try:
        import llama_cpp
    except ImportError as exc:
        print(f"ERROR: llama-cpp-python is not installed: {exc}", file=sys.stderr)
        return 2

    media_type, _ = mimetypes.guess_type(args.image.name)
    if not media_type or not media_type.startswith("image/"):
        parser.error(f"Could not determine an image media type for: {args.image}")

    report: dict[str, object] = {
        "platform": platform.platform(),
        "python": sys.version,
        "llama_cpp_python": getattr(llama_cpp, "__version__", "unknown"),
        "gpu_layers_requested": args.gpu_layers,
        "context_tokens": args.context,
        "model_bytes": args.model.stat().st_size,
        "mmproj_bytes": args.mmproj.stat().st_size,
        "image_bytes": args.image.stat().st_size,
        "nvidia_smi": _nvidia_smi(),
    }

    try:
        engine = LocalQwen25VLEngine(
            args.model,
            args.mmproj,
            n_ctx=args.context,
            n_gpu_layers=args.gpu_layers,
        )
        started = time.perf_counter()
        observation = engine.understand(args.image.read_bytes(), media_type)
        report["inference_seconds"] = round(time.perf_counter() - started, 2)
        report["result"] = observation
        report["status"] = "success"
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:  # Diagnostic must report native runtime failures clearly.
        report["status"] = "failed"
        report["error_type"] = type(exc).__name__
        report["error"] = str(exc)
        print(json.dumps(report, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
