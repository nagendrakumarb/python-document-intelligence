from __future__ import annotations

import base64
from dataclasses import replace

from docintel.cross_page_visuals import VisualAssociation
from docintel.models import (
    ContentBlock,
    DocumentMetadata,
    ExtractedText,
    ExtractionResult,
    SourceLocation,
)
from docintel.question_detection import (
    QuestionBoundaryPolicy,
    detect_question_boundaries,
    finalize_question_record,
)
from docintel.record_assembler import IncrementalRecordAssembler
from docintel.record_spool import RecordUnitSpool
from docintel.source_units import SourceUnit, iter_csv_row_units


def _unit(
    index: int,
    text: str = "",
    *,
    kind: str = "text",
    asset: str | None = None,
    page_number: int | None = None,
    attributes: dict[str, object] | None = None,
) -> SourceUnit:
    page = page_number if page_number is not None else 1 + index // 3
    block = ContentBlock(
        block_id=f"block-{index}",
        sequence=0,
        kind=kind,
        source=SourceLocation(page_number=page, source_region=f"block:{index}"),
        text=text or None,
        asset_id=asset,
        attributes=attributes,
    )
    return SourceUnit(
        unit_id=f"pdf:page:{page}:block:{index}",
        index=index,
        source_kind="pdf_content_block",
        location={"page_number": page, "block_index": index},
        extraction=ExtractionResult(
            metadata=DocumentMetadata(
                source_path="/fixtures/questions.pdf",
                filename="questions.pdf",
                extension=".pdf",
                size_bytes=100,
            ),
            content_type="pdf",
            blocks=(block,),
            images=({"id": asset, "data_base64": "aW1hZ2U="},) if asset else (),
        ),
    )


def test_multiple_questions_are_emitted_when_following_start_confirms_boundary():
    units = (
        _unit(0, "1. What is the first question?"),
        _unit(1, "A) First\nB) Second\nCorrect answer: A\nExplanation: because"),
        _unit(2, "2. What is the second question?"),
    )
    assembler = IncrementalRecordAssembler(detect_question_boundaries)

    assert assembler.add(units[0]) == ()
    assert assembler.add(units[1]) == ()
    completed = assembler.add(units[2])

    assert len(completed) == 1
    assert completed[0].payload["record_type"] == "question"
    assert completed[0].payload["options"] == ["First", "Second"]
    assert completed[0].payload["answers"] == ["A"]
    assert completed[0].payload["explanations"] == ["because"]
    assert "What is the first question?" in completed[0].payload["text"]
    assert assembler.pending_units == (units[2],)


def test_cross_page_question_keeps_continuation_and_visual_context():
    units = (
        _unit(0, "Question 1: Identify the object shown."),
        _unit(1, kind="image", asset="diagram-1"),
        _unit(2, "Choose one option.\nA) Circle\nB) Square", page_number=2),
        _unit(3, "Question 2: Next question."),
    )
    assembler = IncrementalRecordAssembler(detect_question_boundaries)
    completed = ()
    for unit in units:
        completed = assembler.add(unit) or completed

    assert len(completed) == 1
    payload = completed[0].payload
    assert payload["visual_asset_ids"] == ["diagram-1"]
    assert any(block["kind"] == "image" for block in payload["blocks"])
    assert payload["images"] == [{
        "id": "diagram-1",
        "data_base64": "aW1hZ2U=",
        "source_page": 1,
    }]
    assert [item["location"]["page_number"] for item in payload["source_units"]] == [1, 1, 2]


def test_proven_cross_page_fragments_publish_one_composite_and_keep_source_fragments(monkeypatch):
    from docintel import question_detection

    def reconstructed(first, second):
        return VisualAssociation(
            status="reconstructed",
            confidence=0.96,
            fragment_ids=(first.fragment_id, second.fragment_id),
            reason="synthetic verified overlap",
            composite_base64="Y29tcG9zaXRl",
            requires_human_review=False,
        )

    monkeypatch.setattr(question_detection, "associate_visual_fragments", reconstructed)
    units = (
        _unit(0, "Question 1: Complete the diagram."),
        _unit(1, kind="image", asset="fragment-top", page_number=1),
        _unit(2, kind="image", asset="fragment-bottom", page_number=2),
        _unit(3, "Question 2: Next item."),
    )
    units = tuple(
        replace(
            unit,
            extraction=replace(
                unit.extraction,
                images=({
                    "id": unit.extraction.images[0]["id"],
                    "data_base64": base64.b64encode(
                        str(unit.extraction.images[0]["id"]).encode()
                    ).decode("ascii"),
                },),
            ),
        ) if unit.extraction.images else unit
        for unit in units
    )
    completed = detect_question_boundaries(units)
    payload = completed[0].payload

    composite = next(image for image in payload["images"] if image["id"].startswith("composite-"))
    assert composite["data_base64"] == "Y29tcG9zaXRl"
    assert composite["reconstructed_from"] == ["fragment-top", "fragment-bottom"]
    assert {image["id"]: image["target"] for image in payload["images"]} == {
        "fragment-top": "source_fragment",
        "fragment-bottom": "source_fragment",
        composite["id"]: "question",
    }
    assert any(block["kind"] == "composite" for block in payload["blocks"])


def test_keyword_question_headings_without_punctuation_are_recognized():
    units = (
        _unit(0, "Question 12\nIdentify the diagram."),
        _unit(1, "Q13 State the next fact."),
    )

    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    assert "Identify the diagram." in completed[0].payload["text"]


def test_option_labels_do_not_create_question_boundaries():
    units = (
        _unit(0, "1. Select the correct statement."),
        _unit(1, "A) First option\nB) Second option\nC) Third option\nD) Fourth option"),
    )
    assembler = IncrementalRecordAssembler(detect_question_boundaries)
    for unit in units:
        assert assembler.add(unit) == ()
    assert len(assembler.pending_units) == 2


def test_option_labels_beyond_d_are_detected():
    units = (
        _unit(0, "1. Select all that apply."),
        _unit(1, "A) One\nB) Two\nC) Three\nD) Four\nE) Five\nF) Six"),
        _unit(2, "2. Next question."),
    )
    completed = detect_question_boundaries(units)
    assert len(completed) == 1
    assert completed[0].payload["options"] == [
        "One", "Two", "Three", "Four", "Five", "Six",
    ]


def test_ambiguous_missing_options_and_answer_are_flagged_for_review():
    units = (
        _unit(0, "1. Explain the diagram."),
        _unit(1, "2. State the next fact."),
    )
    completed = detect_question_boundaries(units)
    assert len(completed) == 1
    assert completed[0].payload["requires_human_review"] is True
    assert "No option group was confidently identified." in completed[0].payload["review_reasons"]
    assert "No explicit answer marker was identified." in completed[0].payload["review_reasons"]


def test_record_id_is_stable_when_earlier_questions_are_already_consumed():
    units = (
        _unit(0, "1. First?"),
        _unit(1, "2. Second?"),
        _unit(2, "3. Third?"),
    )
    whole_stream = detect_question_boundaries(units)
    isolated_stream = detect_question_boundaries(units[1:])
    assert whole_stream[1].record_id == isolated_stream[0].record_id


def test_final_question_is_emitted_only_on_explicit_end_of_document_flush():
    units = (
        _unit(0, "1. Final question?"),
        _unit(1, "A) Yes\nB) No\nCorrect answer: A"),
    )
    assembler = IncrementalRecordAssembler(
        detect_question_boundaries,
        finalizer=finalize_question_record,
    )
    assert assembler.add(units[0]) == ()
    assert assembler.add(units[1]) == ()
    completed = assembler.flush()
    assert len(completed) == 1
    assert completed[0].payload["boundary_confidence"] == "finalized_at_end_of_document"
    assert assembler.pending_units == ()


def test_generic_assembler_does_not_flush_without_explicit_finalizer():
    assembler = IncrementalRecordAssembler(detect_question_boundaries)
    assembler.add(_unit(0, "1. Keep me pending."))
    assert assembler.flush() == ()
    assert len(assembler.pending_units) == 1



def test_question_markers_are_detected_inside_csv_and_spreadsheet_cells():
    units = (
        _unit(
            0,
            "Question: Question 1: What is the first value?",
            kind="table",
            attributes={
                "headers": ["Question", "Answer"],
                "values": ["Question 1: What is the first value?", "One"],
            },
        ),
        _unit(
            1,
            "Question: Question 2: What is the second value?",
            kind="table",
            attributes={
                "headers": ["Question", "Answer"],
                "values": ["Question 2: What is the second value?", "Two"],
            },
        ),
    )

    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    assert "What is the first value?" in completed[0].payload["text"]

def test_visual_only_question_is_preserved_for_human_review_without_ocr_text():
    units = (
        _unit(0, kind="image", asset="puzzle-1", attributes={"semantic_role": "question_visual"}),
        _unit(1, kind="image", asset="puzzle-2", page_number=2, attributes={"semantic_role": "question_visual"}),
    )
    assembler = IncrementalRecordAssembler(
        detect_question_boundaries,
        finalizer=finalize_question_record,
    )

    assert assembler.add(units[0]) == ()
    completed = assembler.add(units[1])
    assert len(completed) == 1
    payload = completed[0].payload
    assert payload["representation"] == "visual_only"
    assert payload["text"] == ""
    assert payload["visual_asset_ids"] == ["puzzle-1"]
    assert payload["images"][0]["id"] == "puzzle-1"
    assert payload["requires_human_review"] is True
    assert any("Visual-only question candidate" in reason for reason in payload["review_reasons"])

    trailing = assembler.flush()
    assert len(trailing) == 1
    assert trailing[0].payload["representation"] == "visual_only"
    assert trailing[0].payload["images"][0]["id"] == "puzzle-2"


def test_explicitly_decorative_visual_is_not_emitted_as_a_question():
    unit = _unit(
        0,
        kind="image",
        asset="page-logo",
        attributes={"decorative": True, "role": "decorative"},
    )

    assert detect_question_boundaries((unit,)) == ()
    assert finalize_question_record((unit,)) is None



def test_decorative_visual_inside_question_is_excluded_from_review_payload():
    units = (
        _unit(0, "Question 1: Select the correct answer."),
        _unit(1, kind="image", asset="header-logo", attributes={"role": "header_logo"}),
        _unit(2, "A) First\nB) Second"),
        _unit(3, "Question 2: Next item."),
    )

    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    assert completed[0].payload["images"] == []
    assert completed[0].payload["visual_asset_ids"] == []


def test_unclassified_embedded_images_do_not_create_question_boundaries():
    units = (
        _unit(0, kind="image", asset="social-screenshot"),
        _unit(1, "Olawale Kolawole"),
        _unit(2, "Following"),
        _unit(3, "Id"),
    )
    assert detect_question_boundaries(units) == ()
    assert finalize_question_record(units) is None


def test_image_with_ocr_fragments_does_not_become_visual_question():
    unit = _unit(
        0,
        "Olawale Kolawole\nFollowing\nId",
        kind="image",
        asset="social-screenshot",
    )
    assert detect_question_boundaries((unit,)) == ()
    assert finalize_question_record((unit,)) is None


def test_unreferenced_page_images_are_not_attached_to_question():
    question = _unit(0, "1. What is shown?")
    with_unrelated_asset = SourceUnit(
        unit_id=question.unit_id,
        index=question.index,
        source_kind=question.source_kind,
        location=question.location,
        extraction=ExtractionResult(
            metadata=question.extraction.metadata,
            content_type="pdf",
            blocks=question.extraction.blocks,
            images=({"id": "unrelated-screenshot", "data_base64": "c2NyZWVuc2hvdA=="},),
        ),
    )
    next_question = _unit(1, "2. Next question.")
    completed = detect_question_boundaries((with_unrelated_asset, next_question))
    assert len(completed) == 1
    assert completed[0].payload["images"] == []
    assert completed[0].payload["visual_asset_ids"] == []


def test_text_question_with_image_is_classified_as_combined():
    units = (
        _unit(0, "1. Identify the object shown.", kind="text"),
        _unit(1, kind="image", asset="object-1"),
        _unit(2, "2. Next question."),
    )

    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    assert completed[0].payload["representation"] == "combined"
    assert "Identify the object shown." in completed[0].payload["text"]
    assert completed[0].payload["images"][0]["id"] == "object-1"



def test_question_markers_are_detected_when_backend_returns_text_without_blocks():
    metadata = DocumentMetadata(
        source_path="/fixtures/text-only.pdf",
        filename="text-only.pdf",
        extension=".pdf",
        size_bytes=100,
    )

    def text_only_unit(index: int, text: str) -> SourceUnit:
        page = index + 1
        return SourceUnit(
            unit_id=f"pdf:{page}",
            index=index,
            source_kind="pdf_page",
            location={"page_number": page},
            extraction=ExtractionResult(
                metadata=metadata,
                content_type="pdf",
                text=(ExtractedText(text=text, page_number=page),),
                blocks=(),
                engine="text-only-test-backend",
            ),
        )

    units = (
        text_only_unit(0, "1. Which statement is correct?\nA) Alpha\nB) Beta"),
        text_only_unit(1, "2. Which statement follows?"),
    )

    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    assert completed[0].payload["representation"] == "text"
    assert "Which statement is correct?" in completed[0].payload["text"]
    assert completed[0].payload["options"] == ["Alpha", "Beta"]
    assert completed[0].payload["blocks"][0]["attributes"]["fallback_from_extraction_text"] is True



def test_stateful_question_policy_streams_mult_page_record_and_preserves_image_payload(tmp_path):
    units = (
        _unit(0, "Cover page preamble"),
        _unit(1, "Question 1: Identify the object."),
        _unit(2, kind="image", asset="multi-page-image"),
        _unit(3, "The image continues on this page.", page_number=2),
        _unit(4, "A) Circle\nB) Square\nAnswer: B", page_number=3),
        _unit(5, "Question 2: Next item.", page_number=4),
    )
    spool = RecordUnitSpool(tmp_path / "question-spool" / "active")
    policy = QuestionBoundaryPolicy()
    assembler = IncrementalRecordAssembler(policy, spool=spool)

    emitted = []
    for unit in units:
        emitted.extend(assembler.add(unit))

    assert len(emitted) == 1
    payload = emitted[0].payload
    assert payload["text"].startswith("Question 1:")
    assert "Cover page preamble" not in payload["text"]
    assert payload["representation"] == "combined"
    assert payload["images"][0]["id"] == "multi-page-image"
    assert payload["images"][0]["data_base64"] == "aW1hZ2U="
    assert [item["location"]["page_number"] for item in payload["source_units"]] == [
        1, 1, 2, 3
    ]


def test_stateful_question_policy_restores_compact_state_and_finalizes_trailing_record(tmp_path):
    first = _unit(0, "Question 7: First page.")
    second = _unit(1, "Continuation on page two.", page_number=2)
    checkpoint_spool = RecordUnitSpool(tmp_path / "resume-spool" / "active")
    policy = QuestionBoundaryPolicy()
    assembler = IncrementalRecordAssembler(policy, spool=checkpoint_spool)
    assert assembler.add(first) == ()
    assert assembler.add(second) == ()
    state = assembler.pending_state()

    restored_policy = QuestionBoundaryPolicy()
    restored_spool = RecordUnitSpool(state["spool_directory"])
    restored = IncrementalRecordAssembler.from_pending_state(
        restored_policy, state, spool=restored_spool
    )
    final = restored.flush()

    assert len(final) == 1
    assert final[0].payload["ordinal"] == 1
    assert "Continuation on page two." in final[0].payload["text"]
    assert final[0].unit_ids == (first.unit_id, second.unit_id)


def test_stateful_question_policy_waits_for_page_context_before_visual_promotion(tmp_path):
    visual = _unit(0, kind="image", asset="social-screenshot")
    text = _unit(1, "Olawale Kolawole\nFollowing\nId", page_number=1)
    next_page = _unit(2, "Unrelated continuation.", page_number=2)
    assembler = IncrementalRecordAssembler(
        QuestionBoundaryPolicy(),
        spool=RecordUnitSpool(tmp_path / "unclassified-spool" / "active"),
    )
    assert assembler.add(visual) == ()
    assert assembler.add(text) == ()
    assert assembler.add(next_page) == ()
    assert assembler.flush() == ()



def test_stateful_question_policy_builds_records_without_disk_spool():
    first = _unit(0, "Question 3: First record.")
    continuation = _unit(1, "A) Yes\nB) No\nAnswer: A")
    following = _unit(2, "Question 4: Following record.")
    assembler = IncrementalRecordAssembler(QuestionBoundaryPolicy())

    assert assembler.add(first) == ()
    assert assembler.add(continuation) == ()
    completed = assembler.add(following)

    assert len(completed) == 1
    assert completed[0].payload["ordinal"] == 1
    assert "First record." in completed[0].payload["text"]
    assert completed[0].unit_ids == (first.unit_id, continuation.unit_id)



def test_stateful_question_policy_keeps_unlabelled_visual_continuations_across_pages(tmp_path):
    first_visual = _unit(0, kind="image", asset="puzzle-page-one", page_number=1)
    second_visual = _unit(1, kind="image", asset="puzzle-page-two", page_number=2)
    next_question = _unit(2, "Question 8: Next record.", page_number=3)
    assembler = IncrementalRecordAssembler(
        QuestionBoundaryPolicy(),
        spool=RecordUnitSpool(tmp_path / "visual-continuation" / "active"),
    )

    assert assembler.add(first_visual) == ()
    assert assembler.add(second_visual) == ()
    completed = assembler.add(next_question)

    assert len(completed) == 1
    assert completed[0].payload["representation"] == "visual_only"
    assert [image["id"] for image in completed[0].payload["images"]] == [
        "puzzle-page-one", "puzzle-page-two"
    ]
    assert completed[0].unit_ids == (first_visual.unit_id, second_visual.unit_id)



def test_bare_social_post_labels_do_not_create_questions_but_prompts_do():
    units = (
        _unit(0, "55.\nNUMBER\nTHAN\nGREATER"),
        _unit(1, "Olawale Kolawole Following IT Professional Management IT Service 22h"),
        _unit(2, "How our silk dress is made_Did you know?"),
        _unit(3, "What number did you come up with?"),
        _unit(4, "A) 55\nB) 267"),
        _unit(5, "Who falls off first?"),
    )

    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    assert completed[0].payload["ordinal"] == 1
    assert "What number did you come up with?" in completed[0].payload["text"]
    assert "Olawale Kolawole" not in completed[0].payload["text"]
    assert "How our silk dress is made" not in completed[0].payload["text"]


def test_unnumbered_question_prompts_are_detected():
    units = (
        _unit(0, "Who falls off first?"),
        _unit(1, "Can you find the missing number?"),
    )

    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    assert completed[0].payload["ordinal"] == 1
    assert "Who falls off first?" in completed[0].payload["text"]


def test_stateful_question_ordinals_are_sequential_not_copied_from_source_labels():
    units = (
        _unit(0, "Q1 What is the first answer?"),
        _unit(1, "Q1 What is the second answer?"),
        _unit(2, "Question 1: What is the third answer?"),
    )
    assembler = IncrementalRecordAssembler(QuestionBoundaryPolicy())

    emitted = []
    for unit in units:
        emitted.extend(assembler.add(unit))
    emitted.extend(assembler.flush())

    assert [record.payload["ordinal"] for record in emitted] == [1, 2, 3]

def test_stateful_policy_emits_sparse_text_multi_visual_pages_as_reviewable_candidates(tmp_path):
    def page_unit(index, page, kind, asset=None, text=""):
        return _unit(
            index,
            text,
            kind=kind,
            asset=asset,
            page_number=page,
        )

    units = (
        page_unit(0, 1, "text", text="17"),
        page_unit(1, 1, "image", "puzzle-a"),
        page_unit(2, 1, "image", "puzzle-b"),
        page_unit(3, 1, "image", "puzzle-c"),
        page_unit(4, 2, "text", text="23"),
        page_unit(5, 2, "image", "puzzle-d"),
        page_unit(6, 2, "image", "puzzle-e"),
        page_unit(7, 2, "image", "puzzle-f"),
    )
    spool = RecordUnitSpool(tmp_path / "sparse-visual-pages" / "active")
    assembler = IncrementalRecordAssembler(QuestionBoundaryPolicy(), spool=spool)

    first = []
    for unit in units[:4]:
        first.extend(assembler.add(unit))
    assert first == []

    second = assembler.add(units[4])
    assert len(second) == 1
    assert second[0].payload["representation"] == "combined"
    assert second[0].payload["text"] == "17"
    assert [image["id"] for image in second[0].payload["images"]] == [
        "puzzle-a", "puzzle-b", "puzzle-c"
    ]
    assert second[0].payload["requires_human_review"] is True
    assert second[0].payload["boundary_confidence"] == "page_visual_candidate"

    for unit in units[5:]:
        assert assembler.add(unit) == ()
    trailing = assembler.flush()
    assert len(trailing) == 1
    assert [image["id"] for image in trailing[0].payload["images"]] == [
        "puzzle-d", "puzzle-e", "puzzle-f"
    ]
    assert trailing[0].payload["text"] == "23"


def test_sparse_text_with_too_few_visuals_is_not_promoted():
    units = (
        _unit(0, "Olawale"),
        _unit(1, kind="image", asset="profile-photo"),
        _unit(2, "Following", page_number=2),
    )
    assembler = IncrementalRecordAssembler(QuestionBoundaryPolicy())
    for unit in units:
        assert assembler.add(unit) == ()
    assert assembler.flush() == ()



def test_sparse_page_with_linked_image_asset_emits_review_candidate(tmp_path):
    from dataclasses import replace

    source = _unit(0, "17", page_number=1)
    source = replace(
        source,
        extraction=replace(
            source.extraction,
            images=({"id": "linked-puzzle", "data_base64": "aW1hZ2U="},),
        ),
    )
    next_page = _unit(1, "continuation", page_number=2)
    assembler = IncrementalRecordAssembler(
        QuestionBoundaryPolicy(),
        spool=RecordUnitSpool(tmp_path / "linked-asset" / "active"),
    )

    assert assembler.add(source) == ()
    emitted = assembler.add(next_page)
    assert len(emitted) == 1
    payload = emitted[0].payload
    assert payload["boundary_confidence"] == "page_visual_candidate"
    assert payload["representation"] == "combined"
    assert payload["images"][0]["id"] == "linked-puzzle"
    assert payload["visual_asset_ids"] == ["linked-puzzle"]
    assert payload["requires_human_review"] is True
    assert any(block["kind"] == "visual" for block in payload["blocks"])


def test_nonrenderable_cross_page_review_stub_does_not_hide_linked_page_candidate(
    tmp_path,
):
    ghost = _unit(
        0,
        kind="visual",
        page_number=1,
        attributes={
            "association_status": "review_required",
            "requires_human_review": True,
        },
    )
    ghost = replace(ghost, source_kind="cross_page_visual_review")
    linked = _unit(1, "17", page_number=1)
    linked = replace(
        linked,
        extraction=replace(
            linked.extraction,
            images=({"id": "linked-puzzle", "data_base64": "aW1hZ2U="},),
        ),
    )
    next_page = _unit(2, "continuation", page_number=2)
    assembler = IncrementalRecordAssembler(
        QuestionBoundaryPolicy(),
        spool=RecordUnitSpool(tmp_path / "review-stub-linked-candidate" / "active"),
    )

    assert assembler.add(ghost) == ()
    assert assembler.add(linked) == ()
    emitted = assembler.add(next_page)

    assert len(emitted) == 1
    assert emitted[0].payload["boundary_confidence"] == "page_visual_candidate"
    assert [image["id"] for image in emitted[0].payload["images"]] == ["linked-puzzle"]


def test_cross_page_visual_association_keeps_page_candidates_in_one_record(tmp_path):
    first_page = tuple(
        _unit(index, kind="image", asset=f"top-{index}", page_number=1)
        for index in range(3)
    )
    bridge = _unit(
        3,
        kind="visual",
        page_number=2,
        attributes={
            "association_status": "review_required",
            "requires_human_review": True,
        },
    )
    bridge = replace(
        bridge,
        source_kind="cross_page_visual_review",
        location={**bridge.location, "source_pages": [1, 2]},
    )
    second_page = tuple(
        _unit(index, kind="image", asset=f"bottom-{index}", page_number=2)
        for index in range(4, 7)
    )
    next_question = _unit(7, "Question 8: Next item.", page_number=3)
    assembler = IncrementalRecordAssembler(
        QuestionBoundaryPolicy(),
        spool=RecordUnitSpool(tmp_path / "cross-page-visual-record" / "active"),
    )

    emitted = []
    for unit in (*first_page, bridge, *second_page):
        emitted.extend(assembler.add(unit))
    emitted.extend(assembler.add(next_question))

    assert len(emitted) == 1
    assert emitted[0].payload["boundary_confidence"] == "page_visual_candidate"
    assert [image["id"] for image in emitted[0].payload["images"]] == [
        "top-0", "top-1", "top-2", "bottom-4", "bottom-5", "bottom-6"
    ]
    assert [unit["location"]["page_number"] for unit in emitted[0].payload["source_units"]] == [
        1, 1, 1, 2, 2, 2, 2
    ]


def test_inline_labelled_options_are_split_into_individual_choices():
    units = (
        _unit(0, "1. What should you configure? A. Add an OAuth connection setting "
                  "B. Enable anonymous access C. Configure CORS rules "
                  "D. Store passwords directly"),
        _unit(1, "2. Which service should be used next?"),
    )
    completed = detect_question_boundaries(units)
    assert len(completed) == 1
    assert completed[0].payload["options"] == [
        "Add an OAuth connection setting",
        "Enable anonymous access",
        "Configure CORS rules",
        "Store passwords directly",
    ]


def test_inline_option_extraction_keeps_unlabelled_question_text_intact():
    units = (
        _unit(0, "1. What is the purpose of Azure Bot Service?"),
        _unit(1, "2. Next question."),
    )
    completed = detect_question_boundaries(units)
    assert len(completed) == 1
    assert completed[0].payload["options"] == []
    assert "What is the purpose" in completed[0].payload["text"]

def test_unlabelled_inline_choices_are_split_from_question_stem():
    units = (
        _unit(
            0,
            "1. What should you configure? Add an OAuth connection setting to the Azure "
            "Bot Service resource using Azure AD Enable anonymous access in the Bot "
            "Framework Emulator Configure CORSrules on the Bot's App Service "
            "Store user passwords directly in the bot's state storage",
        ),
        _unit(1, "2. Which service should be used next?"),
    )
    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    payload = completed[0].payload
    assert payload["text"].strip().endswith("What should you configure?")
    assert payload["options"] == [
        "Add an OAuth connection setting to the Azure Bot Service resource using Azure AD",
        "Enable anonymous access in the Bot Framework Emulator",
        "Configure CORSrules on the Bot's App Service",
        "Store user passwords directly in the bot's state storage",
    ]
    assert payload["requires_human_review"] is True
    assert any("Unlabelled choices were inferred" in reason for reason in payload["review_reasons"])


def test_labelled_options_exclude_answer_and_explanation_and_leave_clean_stem():
    units = (
        _unit(
            0,
            "1. Which planet is known as the Red Planet?\n"
            "A. Venus\nB. Mars\nC. Jupiter\nD. Mercury\n"
            "Answer: B\nExplanation: Mars is red.",
        ),
        _unit(1, "2. Which planet is largest?"),
    )
    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    payload = completed[0].payload
    assert payload["text"].strip().endswith("Which planet is known as the Red Planet?")
    assert payload["options"] == ["Venus", "Mars", "Jupiter", "Mercury"]
    assert payload["answers"] == ["Answer: B"]
    assert payload["explanations"] == ["Explanation: Mars is red."]







def test_flattened_rag_question_deduplicates_option_labels_and_splits_answer_explanation():
    text = (
        "You are designing a Retrieval-Augmented Generation (RAG) chatbot using Azure OpenAI Service. "
        "The chatbot must answer employee questions strictly based on internal HR policy PDFs stored "
        "in Azure Blob Storage, without retraining the underlying language model. "
        "Which architecture pattern should you use? "
        "A. A. Index the PDFs in Azure AI Search and use the 'Azure OpenAI on your data' integration to ground prompts "
        "B. B. Fine-tune a GPT model on every single PDF whenever an HR policy is updated "
        "C. C. Convert all PDFs to audio using Azure AI Speech and pass the transcripts as system instructions "
        "D. D. Use Azure AI Translator to summarize the PDFs before storing them in Azure Cosmos DB "
        "Correct Answer: A — Using Azure AI Search to index private documents and connecting it via "
        "'Azure OpenAI on your data' implements the RAG pattern. It grounds the model's responses in "
        "up-to-date enterprise data without the cost or complexity of fine-tuning."
    )
    units = (_unit(0, text), _unit(1, "2. Which service stores vector indexes?"))
    payload = detect_question_boundaries(units)[0].payload
    assert payload["text"].strip().endswith("Which architecture pattern should you use?")
    assert payload["options"] == [
        "Index the PDFs in Azure AI Search and use the 'Azure OpenAI on your data' integration to ground prompts",
        "Fine-tune a GPT model on every single PDF whenever an HR policy is updated",
        "Convert all PDFs to audio using Azure AI Speech and pass the transcripts as system instructions",
        "Use Azure AI Translator to summarize the PDFs before storing them in Azure Cosmos DB",
    ]
    assert payload["answers"] == ["A"]
    assert payload["explanations"] == [
        "Using Azure AI Search to index private documents and connecting it via "
        "'Azure OpenAI on your data' implements the RAG pattern. It grounds the model's responses in "
        "up-to-date enterprise data without the cost or complexity of fine-tuning."
    ]


def test_multiline_answer_and_explanation_are_normalized_to_separate_fields():
    units = (
        _unit(0, "1. Which planet is known as the Red Planet?\nA. Venus\nB. Mars\nC. Jupiter\nD. Mercury\nCorrect Answer: B\nExplanation: Mars is red."),
        _unit(1, "2. Which planet is largest?"),
    )
    payload = detect_question_boundaries(units)[0].payload
    assert payload["answers"] == ["B"]
    assert payload["explanations"] == ["Mars is red."]
    assert payload["options"] == ["Venus", "Mars", "Jupiter", "Mercury"]


def test_structured_question_columns_keep_options_out_of_question_text():
    headers = [
        "No", "Topic", "Question", "Option A", "Option B", "Option C",
        "Option D", "Correct Answer", "Explanation",
    ]
    row = [
        "1", "Azure Language", "What should you create in LUIS?",
        "A prebuilt entity", "An intent with diverse example utterances",
        "A phrase list", "A QnA knowledge base",
        "B. An intent with diverse example utterances", "Intents represent user goals.",
    ]
    units = (
        _unit(
            0, "1\\tAzure Language\\tWhat should you create in LUIS?",
            kind="table", attributes={"headers": headers, "rows": [row]},
        ),
        _unit(1, "2. Which deployment keeps data on-premises?"),
    )

    completed = detect_question_boundaries(units)

    assert len(completed) == 1
    payload = completed[0].payload
    assert payload["text"] == "What should you create in LUIS?"
    assert payload["options"] == [
        {"label": "A", "text": "A prebuilt entity"},
        {"label": "B", "text": "An intent with diverse example utterances"},
        {"label": "C", "text": "A phrase list"},
        {"label": "D", "text": "A QnA knowledge base"},
    ]
    assert payload["answers"] == ["B. An intent with diverse example utterances"]
    assert payload["explanations"] == ["Intents represent user goals."]
    assert payload["topic"] == "Azure Language"



def test_csv_pipeline_keeps_five_records_and_all_columns_independent(tmp_path):
    import csv

    headers = ["No", "Topic", "Question", "Option A", "Option B", "Option C",
               "Option D", "Correct Answer", "Explanation"]
    rows = [
        ["1", "Topic 1", "Question one?", "A1", "B1", "C1", "D1", "B. B1", "Why, exactly."],
        ["2", "Topic 2", "Question two?", "A2", "B2", "C2", "D2", "A. A2", "Reason 2."],
        ["3", "Topic 3", "Question three?", "A3", "B3", "C3", "D3", "C. C3", "Reason 3."],
        ["4", "Topic 4", "Question four?", "A4", "B4, with comma", "C4", "D4", "B. B4, with comma", "Quoted, explanation."],
        ["5", "Topic 5", "Question five?", "A5", "B5", "C5", "D5", "D. D5", "Reason 5."],
    ]
    path = tmp_path / "questions.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)

    policy = QuestionBoundaryPolicy()
    units = list(iter_csv_row_units(path))
    assert len(units) == 5
    payloads = []
    for unit in units:
        boundary = next(iter(policy.feed(unit)))
        payloads.append(policy.build_payload(iter((unit,)), boundary))

    assert len(payloads) == 5
    for index, payload in enumerate(payloads):
        assert payload["text"] == rows[index][2]
        assert payload["topic"] == rows[index][1]
        assert payload["options"] == [{"label": letter, "text": rows[index][3 + offset]}
                                      for offset, letter in enumerate("ABCD")]
        assert payload["answers"] == [rows[index][7]]
        assert payload["explanations"] == [rows[index][8]]
        assert payload["source_headers"] == headers
        assert payload["source_row"] == rows[index]
    assert payloads[3]["options"][1] == {"label": "B", "text": "B4, with comma"}
    assert payloads[3]["answers"] == ["B. B4, with comma"]



def test_flattened_custom_ner_question_normalizes_options_answer_and_explanation():
    text = (
        "Your company receives thousands of customer support emails daily. "
        "You need to build a solution using Azure AI Language that automatically extracts custom product SKU codes "
        "(e.g., 'PRD-9021-X') and order numbers that follow specific internal formats. "
        "Which feature should you implement? "
        "A. A. Sentiment Analysis and Opinion Mining "
        "B. B. Custom Named Entity Recognition (Custom NER) "
        "C. C. Language Detection "
        "D. D. Extractive Text Summarization "
        "Correct Answer: B — Custom Named Entity Recognition (Custom NER) allows you to train a model to identify "
        "and extract domain-specific entities (such as internal SKUs or order codes) from unstructured text."
    )
    units = (_unit(0, text), _unit(1, "2. Which service detects language?"))
    payload = detect_question_boundaries(units)[0].payload

    assert payload["text"].strip() == (
        "Your company receives thousands of customer support emails daily. "
        "You need to build a solution using Azure AI Language that automatically extracts custom product SKU codes "
        "(e.g., 'PRD-9021-X') and order numbers that follow specific internal formats. "
        "Which feature should you implement?"
    )
    assert payload["options"] == [
        "Sentiment Analysis and Opinion Mining",
        "Custom Named Entity Recognition (Custom NER)",
        "Language Detection",
        "Extractive Text Summarization",
    ]
    assert payload["answers"] == ["B"]
    assert payload["explanations"] == [
        "Custom Named Entity Recognition (Custom NER) allows you to train a model to identify "
        "and extract domain-specific entities (such as internal SKUs or order codes) from unstructured text."
    ]
