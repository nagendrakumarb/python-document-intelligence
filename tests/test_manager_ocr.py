"""Tests for optional OCR orchestration in the document manager."""

from __future__ import annotations

import base64
from pathlib import Path

from docintel.manager import DocumentIntelligenceManager
from docintel.models import (
    ContentBlock,
    DocumentMetadata,
    ExtractionResult,
    TextObservation,
)
from docintel.ocr import OCRManager


class FakeBackend:
    supported_extensions = (".png",)

    def __init__(self, result: ExtractionResult) -> None:
        self.result = result

    def extract(self, source_path: str | Path) -> ExtractionResult:
        return self.result


class FakeOCREngine:
    name = "fake-ocr"

    def recognize(self, source_path: str | Path) -> tuple[TextObservation, ...]:
        assert Path(source_path).read_bytes() == b"fake-image-bytes"
        return (
            TextObservation(
                text="VISIBLE LABEL 4827",
                engine=self.name,
                confidence=0.91,
                bounding_box=(1.0, 2.0, 30.0, 12.0),
            ),
        )


def test_manager_attaches_ocr_to_originating_image_block() -> None:
    image_bytes = b"fake-image-bytes"
    block = ContentBlock(
        block_id="picture-1",
        sequence=0,
        kind="image",
        asset_id="picture-1",
    )
    extraction = ExtractionResult(
        metadata=DocumentMetadata(
            source_path="diagram.png",
            filename="diagram.png",
            extension=".png",
            size_bytes=len(image_bytes),
        ),
        content_type="png",
        images=(
            {
                "id": "picture-1",
                "mime_type": "image/png",
                "data_base64": base64.b64encode(image_bytes).decode("ascii"),
            },
        ),
        blocks=(block,),
    )
    manager = DocumentIntelligenceManager(
        extraction_service=FakeBackend(extraction),
        ocr_manager=OCRManager(FakeOCREngine()),
    )

    analysis = manager.analyze("diagram.png")

    enriched = analysis.extraction.blocks[0]
    assert enriched.text is None
    assert enriched.asset_id == "picture-1"
    assert enriched.text_observations[0].text == "VISIBLE LABEL 4827"
    assert enriched.text_observations[0].engine == "fake-ocr"
    assert extraction.blocks[0].text_observations == ()
    assert analysis.context.blocks[0] == enriched
    assert analysis.processing_plan.decisions[0].requires_human_review is True



class CountingOCREngine:
    name = "counting-ocr"

    def __init__(self) -> None:
        self.calls = 0

    def recognize(self, source_path: str | Path) -> tuple[TextObservation, ...]:
        self.calls += 1
        return (TextObservation(text=f"IMAGE {self.calls}", engine=self.name),)


def test_manager_resumes_checkpoint_without_repeating_completed_ocr(tmp_path) -> None:
    image_bytes = b"fake-image-bytes"
    blocks = tuple(
        ContentBlock(
            block_id=f"picture-{index}",
            sequence=index,
            kind="image",
            asset_id=f"picture-{index}",
        )
        for index in range(2)
    )
    extraction = ExtractionResult(
        metadata=DocumentMetadata(
            source_path=str(tmp_path / "diagram.png"),
            filename="diagram.png",
            extension=".png",
            size_bytes=len(image_bytes),
        ),
        content_type="png",
        images=tuple(
            {
                "id": f"picture-{index}",
                "mime_type": "image/png",
                "data_base64": base64.b64encode(image_bytes).decode("ascii"),
            }
            for index in range(2)
        ),
        blocks=blocks,
    )
    source = tmp_path / "diagram.png"
    source.write_bytes(b"source-document")
    checkpoint = tmp_path / "diagram.checkpoint.json"
    engine = CountingOCREngine()
    first_manager = DocumentIntelligenceManager(
        extraction_service=FakeBackend(extraction),
        ocr_manager=OCRManager(engine),
    )

    first = first_manager.analyze(
        str(source),
        progress_callback=lambda event: (
            False if event.get("stage") == "ocr" and event.get("completed") == 1 else True
        ),
        checkpoint_path=checkpoint,
    )
    assert len(first.extraction.blocks[0].text_observations) == 1
    assert first.extraction.blocks[1].text_observations == ()
    assert engine.calls == 1

    class MustRestoreCheckpoint:
        def extract(self, source_path: str | Path) -> ExtractionResult:
            raise AssertionError("A valid checkpoint should bypass source extraction.")

    resumed_manager = DocumentIntelligenceManager(
        extraction_service=MustRestoreCheckpoint(),
        ocr_manager=OCRManager(engine),
    )
    resumed = resumed_manager.analyze(str(source), checkpoint_path=checkpoint)

    assert engine.calls == 2
    assert [block.text_observations[0].text for block in resumed.extraction.blocks] == [
        "IMAGE 1",
        "IMAGE 2",
    ]
