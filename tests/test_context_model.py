from docintel.models import (
    ContentBlock,
    ProcessingAction,
    ProcessingDecision,
    ProcessingPlan,
    SourceLocation,
    TextObservation,
)


def test_visual_block_keeps_ocr_text_attached_to_its_image() -> None:
    block = ContentBlock(
        block_id="page-1-visual-1",
        sequence=0,
        kind="visual",
        source=SourceLocation(page_number=1, bounding_box=(10, 20, 300, 240)),
        asset_id="image-1",
        text_observations=(
            TextObservation(
                text="START",
                engine="easyocr",
                confidence=0.97,
                bounding_box=(30, 40, 80, 60),
            ),
        ),
    )

    assert block.kind == "visual"
    assert block.asset_id == "image-1"
    assert block.text_observations[0].text == "START"
    assert block.text_observations[0].engine == "easyocr"
    assert block.source.page_number == 1


def test_processing_plan_can_request_multimodal_review() -> None:
    actions: tuple[ProcessingAction, ...] = (
        "multimodal_understanding",
        "human_review",
    )
    decision = ProcessingDecision(
        block_id="puzzle-image",
        actions=actions,
        rationale="Text and visual relationships must be interpreted together.",
        confidence=0.72,
        requires_human_review=True,
    )
    plan = ProcessingPlan(decisions=(decision,))

    assert plan.decisions[0].actions == actions
    assert plan.decisions[0].requires_human_review
