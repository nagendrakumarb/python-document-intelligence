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

    def extract(
        self,
        source_path: str | Path,
        progress_callback=None,
    ) -> ExtractionResult:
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

    events = []
    analysis = manager.analyze(
        "diagram.png",
        progress_callback=lambda event: events.append(event) or True,
    )

    stages = [event["stage"] for event in events]
    assert "ocr_attempt_starting" in stages
    assert "ocr_attempt_completed" in stages
    completed_event = next(event for event in events if event["stage"] == "ocr_attempt_completed")
    assert "1 text observation" in completed_event["detail"]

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
            not (event.get("stage") == "ocr" and event.get("completed") == 1)
        ),
        checkpoint_path=checkpoint,
    )
    assert len(first.extraction.blocks[0].text_observations) == 1
    assert first.extraction.blocks[1].text_observations == ()
    assert engine.calls == 1

    class MustRestoreCheckpoint:
        def extract(self, source_path: str | Path, progress_callback=None) -> ExtractionResult:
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



def test_checkpoint_resume_preserves_interleaved_block_order(tmp_path) -> None:
    image_bytes = b"fake-image-bytes"
    blocks = (
        ContentBlock(block_id="text-1", sequence=0, kind="text", text="Before"),
        ContentBlock(block_id="image-1", sequence=1, kind="image", asset_id="image-1"),
        ContentBlock(block_id="text-2", sequence=2, kind="text", text="Between"),
        ContentBlock(block_id="image-2", sequence=3, kind="image", asset_id="image-2"),
    )
    extraction = ExtractionResult(
        metadata=DocumentMetadata(
            source_path=str(tmp_path / "source.png"),
            filename="source.png",
            extension=".png",
            size_bytes=len(image_bytes),
        ),
        content_type="png",
        images=tuple(
            {
                "id": f"image-{index}",
                "mime_type": "image/png",
                "data_base64": base64.b64encode(image_bytes).decode("ascii"),
            }
            for index in (1, 2)
        ),
        blocks=blocks,
    )
    source = tmp_path / "source.png"
    source.write_bytes(b"source-document")
    checkpoint = tmp_path / "resume.json"
    engine = CountingOCREngine()
    manager = DocumentIntelligenceManager(
        extraction_service=FakeBackend(extraction),
        ocr_manager=OCRManager(engine),
    )

    manager.analyze(
        str(source),
        progress_callback=lambda event: not (
            event.get("stage") == "ocr" and event.get("completed") == 1
        ),
        checkpoint_path=checkpoint,
    )

    class MustRestoreCheckpoint:
        def extract(self, source_path: str | Path, progress_callback=None) -> ExtractionResult:
            raise AssertionError("Resume must restore the checkpointed extraction.")

    resumed = DocumentIntelligenceManager(
        extraction_service=MustRestoreCheckpoint(),
        ocr_manager=OCRManager(engine),
    ).analyze(str(source), checkpoint_path=checkpoint)

    assert [block.block_id for block in resumed.extraction.blocks] == [
        "text-1",
        "image-1",
        "text-2",
        "image-2",
    ]
    assert resumed.extraction.blocks[0].text == "Before"
    assert resumed.extraction.blocks[2].text == "Between"
    image_observations = [
        block.text_observations[0].text
        for block in resumed.extraction.blocks
        if block.kind == "image"
    ]
    assert image_observations == ["IMAGE 1", "IMAGE 2"]
    assert engine.calls == 2


def test_manager_reextracts_when_checkpoint_source_changes(tmp_path) -> None:
    source = tmp_path / "source.png"
    source.write_bytes(b"original source")
    checkpoint = tmp_path / "source.checkpoint.json"
    extraction = ExtractionResult(
        metadata=DocumentMetadata(
            source_path=str(source),
            filename=source.name,
            extension=".png",
            size_bytes=len(source.read_bytes()),
        ),
        content_type="png",
    )

    class CountingBackend(FakeBackend):
        def __init__(self, result: ExtractionResult) -> None:
            super().__init__(result)
            self.calls = 0

        def extract(self, source_path: str | Path, progress_callback=None) -> ExtractionResult:
            self.calls += 1
            return self.result

    backend = CountingBackend(extraction)
    manager = DocumentIntelligenceManager(extraction_service=backend)
    manager.analyze(str(source), checkpoint_path=checkpoint)
    assert backend.calls == 1

    source.write_bytes(b"changed source bytes")
    manager.analyze(str(source), checkpoint_path=checkpoint)

    assert backend.calls == 2


def test_manager_reports_ocr_skipped_when_image_bytes_are_unavailable() -> None:
    block = ContentBlock(
        block_id="picture-without-bytes",
        sequence=0,
        kind="image",
        asset_id="picture-without-bytes",
    )
    extraction = ExtractionResult(
        metadata=DocumentMetadata(
            source_path="missing-image.png",
            filename="missing-image.png",
            extension=".png",
            size_bytes=0,
        ),
        content_type="png",
        images=({"id": "picture-without-bytes", "mime_type": "image/png"},),
        blocks=(block,),
    )
    engine = CountingOCREngine()
    manager = DocumentIntelligenceManager(
        extraction_service=FakeBackend(extraction),
        ocr_manager=OCRManager(engine),
    )
    events = []

    manager.analyze("missing-image.png", progress_callback=lambda event: events.append(event) or True)

    skipped = next(event for event in events if event["stage"] == "ocr_block_skipped")
    assert "no embedded image bytes" in skipped["detail"]
    assert not any(event["stage"] == "ocr_attempt_started" for event in events)
    assert engine.calls == 0



def test_failed_ocr_is_retried_after_checkpoint_resume(tmp_path) -> None:
    image_bytes = b"fake-image-bytes"
    source = tmp_path / "diagram.png"
    source.write_bytes(b"source-document")
    checkpoint = tmp_path / "diagram.checkpoint.json"
    block = ContentBlock(
        block_id="picture-retry",
        sequence=0,
        kind="image",
        asset_id="picture-retry",
    )
    extraction = ExtractionResult(
        metadata=DocumentMetadata(
            source_path=str(source),
            filename=source.name,
            extension=".png",
            size_bytes=len(image_bytes),
        ),
        content_type="png",
        images=({
            "id": "picture-retry",
            "mime_type": "image/png",
            "data_base64": base64.b64encode(image_bytes).decode("ascii"),
        },),
        blocks=(block,),
    )

    class FlakyOCREngine:
        name = "flaky-ocr"

        def __init__(self) -> None:
            self.calls = 0

        def recognize(self, source_path: str | Path) -> tuple[TextObservation, ...]:
            self.calls += 1
            if self.calls == 1:
                from docintel.errors import ExtractionError
                raise ExtractionError("temporary OCR engine failure")
            return (TextObservation(text="RECOVERED", engine=self.name),)

    engine = FlakyOCREngine()
    first = DocumentIntelligenceManager(
        extraction_service=FakeBackend(extraction),
        ocr_manager=OCRManager(engine),
    ).analyze(str(source), checkpoint_path=checkpoint)
    assert first.extraction.blocks[0].text_observations == ()
    assert any("temporary OCR engine failure" in warning for warning in first.extraction.warnings)

    class MustRestoreCheckpoint:
        def extract(self, source_path: str | Path, progress_callback=None) -> ExtractionResult:
            raise AssertionError("Resume should restore extraction and retry failed OCR.")

    resumed = DocumentIntelligenceManager(
        extraction_service=MustRestoreCheckpoint(),
        ocr_manager=OCRManager(engine),
    ).analyze(str(source), checkpoint_path=checkpoint)

    assert engine.calls == 2
    assert resumed.extraction.blocks[0].text_observations[0].text == "RECOVERED"



def test_invalid_embedded_image_bytes_are_reported_without_crashing(tmp_path) -> None:
    source = tmp_path / "invalid-image.png"
    source.write_bytes(b"source-document")
    checkpoint = tmp_path / "invalid-image.checkpoint.json"
    block = ContentBlock(
        block_id="picture-invalid-bytes",
        sequence=0,
        kind="image",
        asset_id="picture-invalid-bytes",
    )
    extraction = ExtractionResult(
        metadata=DocumentMetadata(
            source_path=str(source),
            filename=source.name,
            extension=".png",
            size_bytes=0,
        ),
        content_type="png",
        images=({
            "id": "picture-invalid-bytes",
            "mime_type": "image/png",
            "data_base64": "not-valid-base64!",
        },),
        blocks=(block,),
    )
    engine = CountingOCREngine()
    events = []

    analysis = DocumentIntelligenceManager(
        extraction_service=FakeBackend(extraction),
        ocr_manager=OCRManager(engine),
    ).analyze(
        str(source),
        progress_callback=lambda event: events.append(event) or True,
        checkpoint_path=checkpoint,
    )

    assert analysis.extraction.blocks[0] == block
    assert any(event["stage"] == "ocr_input_preparation_failed" for event in events)
    assert engine.calls == 0

    class MustRestoreCheckpoint:
        def extract(self, source_path: str | Path, progress_callback=None) -> ExtractionResult:
            raise AssertionError("Resume must reuse the saved extraction checkpoint.")

    resumed_events = []
    resumed = DocumentIntelligenceManager(
        extraction_service=MustRestoreCheckpoint(),
        ocr_manager=OCRManager(engine),
    ).analyze(
        str(source),
        progress_callback=lambda event: resumed_events.append(event) or True,
        checkpoint_path=checkpoint,
    )

    assert resumed.extraction.blocks[0] == block
    assert any(event["stage"] == "ocr_input_preparation_failed" for event in resumed_events)
    assert engine.calls == 0
