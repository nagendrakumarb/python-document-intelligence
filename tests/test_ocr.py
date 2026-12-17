from pathlib import Path

import pytest

from docintel.errors import ExtractionError
from docintel.models import ContentBlock, SourceLocation, TextObservation
from docintel.ocr import EasyOCREngine, OCRManager


class FakeEngine:
    name = "fake-ocr"

    def recognize(self, source_path):
        return (
            TextObservation(
                text="START",
                engine=self.name,
                confidence=0.98,
                bounding_box=(10.0, 20.0, 80.0, 45.0),
            ),
        )


def test_ocr_observations_remain_attached_to_original_visual_block(tmp_path: Path):
    image_path = tmp_path / "diagram.png"
    image_path.write_bytes(b"fake image bytes")
    original = ContentBlock(
        block_id="diagram-1",
        sequence=3,
        kind="visual",
        source=SourceLocation(page_number=2, bounding_box=(5, 6, 100, 120)),
        asset_id="asset-123",
    )

    updated, result = OCRManager(FakeEngine()).recognize_block(original, image_path)

    assert updated.block_id == original.block_id
    assert updated.asset_id == original.asset_id
    assert updated.source == original.source
    assert updated.kind == "visual"
    assert updated.text_observations[0].text == "START"
    assert updated.text_observations[0].confidence == 0.98
    assert result.engine == "fake-ocr"
    assert result.source_path == str(image_path.resolve())
    assert original.text_observations == ()


def test_ocr_rejects_non_visual_blocks(tmp_path: Path):
    block = ContentBlock(block_id="text-1", sequence=0, kind="text")
    with pytest.raises(ValueError, match="image, visual, or composite"):
        OCRManager(FakeEngine()).recognize_block(block, tmp_path / "unused.png")


def test_easyocr_is_not_loaded_when_engine_is_created():
    assert EasyOCREngine()._reader is None


def test_missing_easyocr_dependency_has_install_guidance(monkeypatch, tmp_path: Path):
    engine = EasyOCREngine()
    image_path = tmp_path / "sample.png"
    image_path.write_bytes(b"image")

    def missing_import():
        raise ImportError("not installed")

    monkeypatch.setattr(engine, "_get_reader", missing_import)
    with pytest.raises(ExtractionError, match=r"\[ocr\]"):
        engine.recognize(image_path)
