"""Optional OCR engine adapters and context-preserving orchestration."""

from dataclasses import dataclass, replace
from pathlib import Path
from collections.abc import Sequence
from typing import Protocol

from docintel.errors import ExtractionError
from docintel.models import ContentBlock, TextObservation


@dataclass(frozen=True, slots=True)
class OCRResult:
    """Recognized observations with engine identity and source path."""

    observations: tuple[TextObservation, ...]
    engine: str
    source_path: str


class OCREngine(Protocol):
    """Common contract for interchangeable OCR engines."""

    name: str

    def recognize(self, source_path: str | Path) -> tuple[TextObservation, ...]:
        """Recognize text without modifying the source image."""


class EasyOCREngine:
    """Lazy EasyOCR adapter; model loading happens only on first recognition."""

    name = "easyocr"

    def __init__(
        self,
        languages: Sequence[str] = ("en",),
        gpu: bool = False,
        model_storage_directory: str | None = None,
    ) -> None:
        self.languages = tuple(languages)
        self.gpu = gpu
        self.model_storage_directory = model_storage_directory
        self._reader = None

    def _get_reader(self):
        if self._reader is None:
            try:
                import easyocr
            except ImportError as exc:
                raise ExtractionError(
                    "EasyOCR requires optional dependencies. "
                    'Install with: pip install "python-document-intelligence[ocr]"'
                ) from exc
            kwargs = {"gpu": self.gpu}
            if self.model_storage_directory is not None:
                kwargs["model_storage_directory"] = self.model_storage_directory
            self._reader = easyocr.Reader(list(self.languages), **kwargs)
        return self._reader

    def recognize(self, source_path: str | Path) -> tuple[TextObservation, ...]:
        path = Path(source_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"OCR image does not exist: {path}")
        try:
            results = self._get_reader().readtext(str(path))
        except ImportError as exc:
            raise ExtractionError(
                "EasyOCR requires optional dependencies. "
                'Install with: pip install "python-document-intelligence[ocr]"'
            ) from exc
        except Exception as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise ExtractionError(f"EasyOCR could not process '{path}': {exc}") from exc

        observations: list[TextObservation] = []
        for result in results:
            if len(result) < 3:
                continue
            polygon, text, confidence = result[0], str(result[1]), float(result[2])
            if not text.strip():
                continue
            points = [(float(point[0]), float(point[1])) for point in polygon]
            bbox = (
                min(point[0] for point in points),
                min(point[1] for point in points),
                max(point[0] for point in points),
                max(point[1] for point in points),
            ) if points else None
            observations.append(
                TextObservation(
                    text=text,
                    engine=self.name,
                    confidence=max(0.0, min(1.0, confidence)),
                    bounding_box=bbox,
                )
            )
        return tuple(observations)


class OCRManager:
    """Run OCR and retain observations on their originating visual block."""

    def __init__(self, engine: OCREngine | None = None) -> None:
        self.engine = engine or EasyOCREngine()

    def recognize_image(self, source_path: str | Path) -> OCRResult:
        path = Path(source_path).expanduser().resolve()
        return OCRResult(
            observations=self.engine.recognize(path),
            engine=self.engine.name,
            source_path=str(path),
        )

    def attach_observations(
        self,
        block: ContentBlock,
        observations: Sequence[TextObservation],
    ) -> ContentBlock:
        """Return an enriched immutable block without changing its asset or provenance."""
        if block.kind not in {"image", "visual", "composite"}:
            raise ValueError("OCR observations require an image, visual, or composite block.")
        return replace(
            block,
            text_observations=block.text_observations + tuple(observations),
        )

    def recognize_block(
        self,
        block: ContentBlock,
        source_path: str | Path,
    ) -> tuple[ContentBlock, OCRResult]:
        """Recognize an image and return its original block with attached observations."""
        if block.kind not in {"image", "visual", "composite"}:
            raise ValueError("OCR can only process image, visual, or composite blocks.")
        result = self.recognize_image(source_path)
        return self.attach_observations(block, result.observations), result
