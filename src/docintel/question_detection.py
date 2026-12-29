"""Conservative question-boundary detection over ordered document source units."""

from __future__ import annotations

import base64
import binascii
import hashlib
import itertools
import re
from typing import Any

from docintel.cross_page_visuals import VisualFragment, associate_visual_fragments
from docintel.record_assembler import RecordBoundary
from docintel.source_units import SourceUnit

_QUESTION_START = re.compile(
    r"^\s*(?:(?:question|q)\s*(?P<keyword_number>\d{1,4})(?:\s*[.)/:\-]\s*|\s+|$)|(?P<number>\d{1,4})\s*[.)/:\-]\s*)(?P<content>.*)$",
    re.IGNORECASE,
)
_OPTION_LINE = re.compile(r"^\s*\(?[A-Ha-h]\)?[.)]\s+")
_INLINE_OPTION = re.compile(r"(?<![A-Za-z0-9])\(?([A-Ha-h])\)?[.)]\s+")
_ANSWER_LINE = re.compile(r"^\s*(?:correct\s+answer|answer|ans)\s*[:.)\-]", re.IGNORECASE)
_EXPLANATION_LINE = re.compile(r"^\s*(?:explanation|solution|reason)\s*[:.)\-]", re.IGNORECASE)


def _block_text(unit: SourceUnit) -> list[tuple[dict[str, Any], str]]:
    found: list[tuple[dict[str, Any], str]] = []
    for block in unit.extraction.blocks:
        text = block.text or ""
        if block.text_observations:
            observed = "\n".join(item.text for item in block.text_observations)
            text = "\n".join(part for part in (text, observed) if part)
        if text.strip():
            found.append(({
                "block_id": block.block_id,
                "kind": block.kind,
                "source": {
                    "page_number": block.source.page_number,
                    "sheet_name": block.source.sheet_name,
                    "source_region": block.source.source_region,
                    "bounding_box": block.source.bounding_box,
                },
                "asset_id": block.asset_id,
                "attributes": block.attributes or {},
            }, text))
        elif block.kind in {"image", "visual", "composite"}:
            found.append(({
                "block_id": block.block_id,
                "kind": block.kind,
                "source": {
                    "page_number": block.source.page_number,
                    "sheet_name": block.source.sheet_name,
                    "source_region": block.source.source_region,
                    "bounding_box": block.source.bounding_box,
                },
                "asset_id": block.asset_id,
                "attributes": block.attributes or {},
            }, ""))
    # Some adapters populate ExtractionResult.text without normalized
    # ContentBlock instances. In that shape the page fallback unit still
    # contains usable native/OCR text, but block-only detection would silently
    # treat it as empty. Add those segments only when no block supplied text,
    # avoiding duplicate text when normalized blocks are available.
    if not any(text.strip() for _, text in found):
        for index, segment in enumerate(unit.extraction.text):
            if not segment.text.strip():
                continue
            found.append(({
                "block_id": f"text-segment:{index}",
                "kind": "text",
                "source": {
                    "page_number": segment.page_number or unit.location.get("page_number"),
                    "sheet_name": segment.sheet_name,
                    "source_region": segment.source_region,
                    "bounding_box": None,
                },
                "asset_id": None,
                "attributes": {"fallback_from_extraction_text": True},
            }, segment.text))
    return found


_QUESTION_HOW_START = re.compile(
    r"^how\s+(?:many|much|long|far|often|soon|old|do|does|did|is|are|was|were|can|could|would|should|will)\b",
    re.IGNORECASE,
)
_QUESTION_PROMPT_START = re.compile(
    r"^(?:(?:what|which|who|whom|whose|where|when|why)\b"
    r"|how\s+(?:many|much|long|far|often|soon|old|do|does|did|is|are|was|were|can|could|would|should|will)\b"
    r"|(?:can|could|would|should|will|shall|is|are|was|were|do|does|did|has|have|had)\s+(?:you|we|i|the|this|that|a|an|any|someone|something)\b"
    r"|(?:identify|select|choose|calculate|compute|determine|find|complete|match|state|explain|describe|define|name|list|give|write|solve|evaluate|compare|classify|derive|prove|show|consider|given|read|refer|look|observe|study|use|using)\b)",
    re.IGNORECASE,
)


def _looks_like_question_prompt(text: str) -> bool:
    candidate = text.strip()
    if not candidate:
        return False
    first_line = candidate.splitlines()[0].strip()
    # Flattened PDF/OCR output can place the question mark and all choices
    # on the same line. Treat a genuine interrogative sentence followed by
    # labelled choices as a prompt even when its first words are contextual.
    question_mark = first_line.find("?")
    if question_mark >= 0:
        suffix = first_line[question_mark + 1:]
        if _INLINE_OPTION.search(suffix) or not suffix.strip():
            return True
    # "How our product is made — did you know?" is a post title, not a
    # question prompt. Accept "How" only with interrogative auxiliaries or
    # quantity words (How many / How do / How is ...). Apply this guard before
    # the generic trailing-question-mark check so a title is not promoted.
    if first_line.casefold().startswith("how ") and not _QUESTION_HOW_START.match(first_line):
        return False
    return first_line.endswith("?") or bool(_QUESTION_PROMPT_START.match(first_line))


def _marker_in_text(text: str) -> tuple[str, str] | None:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        match = _QUESTION_START.match(line)
        if match:
            keyword_number = match.group("keyword_number")
            number = keyword_number or match.group("number")
            content = match.group("content").strip()
            # Explicit "Question N:" / "Q N" labels are strong structural
            # boundaries even when their short heading is descriptive
            # ("First page", "Next item") rather than interrogative.
            if keyword_number is not None:
                if not content and index + 1 < len(lines):
                    content = lines[index + 1]
                return number, content
            if _looks_like_question_prompt(content):
                return number, content
            if (
                not content
                and index + 1 < len(lines)
                and _looks_like_question_prompt(lines[index + 1])
            ):
                return number, lines[index + 1]
            # Numbered continuation labels such as "2. Next question" are
            # common in extracted documents and still denote a new boundary.
            if re.match(r"^next\s+(?:question|item|problem|part)\b", content, re.IGNORECASE):
                return number, content
            continue
        # Many real-world question collections omit numbering. Recognize
        # explicit interrogative/directive prompts without promoting bare
        # page numbers, profile metadata, post titles or marketing copy.
        if _looks_like_question_prompt(line):
            return "0", line
    return None


def _is_decorative_visual(metadata: dict[str, Any]) -> bool:
    """Recognize explicit decorative roles without guessing from image pixels."""
    attributes = metadata.get("attributes")
    values: dict[str, Any] = attributes if isinstance(attributes, dict) else metadata
    for key in ("decorative", "is_decorative"):
        if values.get(key) is True:
            return True
    for key in ("role", "semantic_role", "content_role", "classification", "artifact_role"):
        value = values.get(key)
        if isinstance(value, str) and value.strip().casefold().replace("-", "_") in {
            "decorative", "ornamental", "background", "watermark", "header_logo", "footer_logo",
        }:
            return True
    return False


def _text_context_pages(units: tuple[SourceUnit, ...]) -> frozenset[int | None]:
    """Index pages containing text once, avoiding repeated whole-document scans."""
    pages: set[int | None] = set()
    for candidate in units:
        fallback_page = candidate.location.get("page_number")
        for metadata, text in _block_text(candidate):
            if not text.strip():
                continue
            page = metadata.get("source", {}).get("page_number") or fallback_page
            pages.add(page)
    return frozenset(pages)


def _question_start(
    unit: SourceUnit,
    text_context_pages: frozenset[int | None] | None = None,
    *,
    infer_image_only: bool = True,
) -> tuple[str, str] | None:
    for metadata, text in _block_text(unit):
        marker = _marker_in_text(text)
        if marker is not None:
            return marker

        # Spreadsheet and table adapters retain cell values separately from
        # their display text. Inspect those values as a downstream question
        # policy without changing the domain-neutral source representation.
        attributes = metadata.get("attributes")
        if not isinstance(attributes, dict):
            continue
        candidates: list[Any] = []
        values = attributes.get("values")
        if isinstance(values, (list, tuple)):
            candidates.extend(values)
        rows = attributes.get("rows")
        if isinstance(rows, (list, tuple)):
            candidates.extend(
                value
                for row in rows
                if isinstance(row, (list, tuple))
                for value in row
            )
        table_structure = attributes.get("table_structure")
        if isinstance(table_structure, dict):
            cells = table_structure.get("cells")
            if isinstance(cells, list):
                candidates.extend(
                    cell.get("text", "")
                    for cell in cells
                    if isinstance(cell, dict)
                )
        for value in candidates:
            marker = _marker_in_text(str(value or ""))
            if marker is not None:
                return marker
    # An embedded image is not automatically a question. A visual-only page
    # with exactly one non-decorative image and no accompanying text is a
    # plausible visual question and must reach human review. If OCR/text
    # fragments accompany the image (for example, screenshot controls or
    # profile labels), do not promote the image or those fragments into a
    # question unless the adapter explicitly assigns a question role.
    visual_blocks = [
        metadata for metadata, _ in _block_text(unit)
        if metadata.get("kind") in {"image", "visual", "composite"}
        and not _is_decorative_visual(metadata)
    ]
    page_number = unit.location.get("page_number")
    has_text_context = (
        page_number in text_context_pages
        if text_context_pages is not None
        else any(text.strip() for _, text in _block_text(unit))
    )
    for metadata in visual_blocks:
        attributes = metadata.get("attributes")
        values = attributes if isinstance(attributes, dict) else {}
        role = next((
            values.get(key) for key in
            ("role", "semantic_role", "content_role", "classification", "artifact_role")
            if isinstance(values.get(key), str)
        ), "")
        normalized_role = str(role).strip().casefold().replace("-", "_").replace(" ", "_")
        explicitly_question = normalized_role in {
            "question", "question_visual", "visual_question", "puzzle_question",
        }
        image_only_candidate = (
            infer_image_only
            and not has_text_context
            and len(visual_blocks) == 1
            and len(unit.extraction.images) == 1
        )
        if not explicitly_question and not image_only_candidate:
            continue
        asset_id = metadata.get("asset_id") or metadata.get("block_id")
        if any(
            str(image.get("id") or "") == str(asset_id)
            and bool(image.get("data_base64"))
            for image in unit.extraction.images
        ):
            page = metadata.get("source", {}).get("page_number") or unit.location.get("page_number") or 1
            return str(page), ""

    return None


def _stable_record_id(units: tuple[SourceUnit, ...]) -> str:
    first = units[0]
    source = first.extraction.metadata.source_path
    location = repr(sorted(first.location.items()))
    raw = f"{source}|{first.unit_id}|{location}"
    return "question-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]



def _reconstruct_cross_page_visuals(units, images, blocks, visual_ids) -> None:
    """Append geometrically proven composites while retaining original fragments."""
    block_by_asset = {}
    for unit in units:
        for metadata, _ in _block_text(unit):
            if metadata.get("kind") not in {"image", "visual", "composite"}:
                continue
            asset_id = metadata.get("asset_id") or metadata.get("block_id")
            if asset_id:
                block_by_asset[str(asset_id)] = {
                    **metadata,
                    "page_number": metadata.get("source", {}).get("page_number")
                    or unit.location.get("page_number"),
                    "page_width": unit.location.get("page_width"),
                    "page_height": unit.location.get("page_height"),
                    "coordinate_origin": unit.location.get("coordinate_origin"),
                    "page_rotation": unit.location.get("page_rotation", 0),
                }

    fragments = []
    for image in images:
        image_id = str(image.get("id") or image.get("asset_id") or "")
        metadata = block_by_asset.get(image_id)
        if not metadata or not image.get("data_base64"):
            continue
        source = metadata.get("source") or {}
        bbox = source.get("bounding_box")
        try:
            bbox = tuple(float(value) for value in bbox) if bbox else None
            if bbox is not None and len(bbox) != 4:
                bbox = None
            page = int(metadata.get("page_number") or image.get("source_page") or 0)
        except (TypeError, ValueError):
            continue
        if page < 1:
            continue
        fragments.append((VisualFragment(
            fragment_id=image_id,
            page_number=page,
            data_base64=str(image["data_base64"]),
            bounding_box=bbox,
            page_width=metadata.get("page_width"),
            page_height=metadata.get("page_height"),
            coordinate_origin=metadata.get("coordinate_origin"),
            page_rotation=int(metadata.get("page_rotation") or 0),
        ), image))

    fragments.sort(key=lambda item: (item[0].page_number, item[0].fragment_id))
    existing_ids = {str(image.get("id") or image.get("asset_id") or "") for image in images}
    for index, (first, _) in enumerate(fragments):
        for second, _ in fragments[index + 1:]:
            if second.page_number > first.page_number + 1:
                break
            if second.page_number != first.page_number + 1:
                continue
            try:
                association = associate_visual_fragments(first, second)
            except (ImportError, ValueError):
                # A malformed/unsupported fragment must not fail the document
                # import; keep its original bytes and provenance for review.
                continue
            if association.status != "reconstructed" or not association.composite_base64:
                continue
            composite_id = "composite-" + hashlib.sha256(
                "|".join(association.fragment_ids).encode("utf-8")
            ).hexdigest()[:20]
            if composite_id in existing_ids:
                continue
            existing_ids.add(composite_id)
            images.append({
                "id": composite_id,
                "asset_id": composite_id,
                "data_base64": association.composite_base64,
                "media_type": association.media_type,
                "target": "question",
                "source_page": first.page_number,
                "source_region": composite_id,
                "reconstructed_from": list(association.fragment_ids),
                "reconstruction_confidence": association.confidence,
                "requires_human_review": association.requires_human_review,
            })
            for image in images:
                image_id = str(image.get("id") or image.get("asset_id") or "")
                if image_id in association.fragment_ids:
                    image["target"] = "source_fragment"
            visual_ids.append(composite_id)
            blocks.append({
                "block_id": composite_id,
                "kind": "composite",
                "source": {"page_number": first.page_number, "bounding_box": None},
                "asset_id": composite_id,
                "attributes": {
                    "semantic_role": "question_visual",
                    "reconstructed_from": list(association.fragment_ids),
                    "reconstruction_confidence": association.confidence,
                    "requires_human_review": association.requires_human_review,
                },
                "text": "",
            })

_OPTION_METADATA = re.compile(
    r"\n\s*(?:correct\s+answer|answer|ans|explanation|solution|reason)\s*[:.)\-].*$",
    re.IGNORECASE | re.DOTALL,
)
_UNLABELLED_OPTION_START = re.compile(
    r"(?<![A-Za-z])\b(Add|Allow|Assign|Build|Choose|Configure|Connect|Create|Define|"
    r"Disable|Enable|Ensure|Install|Integrate|Keep|Make|Map|Move|Open|Provide|Remove|"
    r"Replace|Select|Set|Store|Turn|Use|Validate|Verify)\s+"
)


def _clean_option(value: str) -> str:
    cleaned = _OPTION_METADATA.split(value.strip(), maxsplit=1)[0].strip()
    # Some extractors include the option label both as a structural marker
    # and in the option text (for example, "A. A. Index ...").
    # The structural option marker has already been removed by the caller.
    # Some PDF/OCR extractors repeat it inside the option text ("A. A. Text").
    # Remove one remaining leading label unconditionally.
    return re.sub(
        r"^\s*\(?[A-H]\)?[.)]\s+",
        "",
        cleaned,
        count=1,
        flags=re.IGNORECASE,
    )


_ANSWER_MARKER = re.compile(
    r"(?i)(?:^|\s)(?:correct\s+answer|answer|ans)\s*[:.)\-]\s*"
)
_EXPLANATION_MARKER = re.compile(
    r"(?i)(?:^|\s)(?:explanation|solution|reason)\s*[:.)\-]\s*"
)


def _extract_answer_and_explanation(text: str) -> tuple[str, str]:
    """Separate an answer key and explanation, including flattened metadata."""
    answer_match = _ANSWER_MARKER.search(text)
    if answer_match is None:
        return "", ""
    tail = text[answer_match.end():].strip()
    explanation_match = _EXPLANATION_MARKER.search(tail)
    if explanation_match is not None:
        answer_part = tail[:explanation_match.start()].strip()
        explanation = tail[explanation_match.end():].strip()
    else:
        split = re.match(r"^([A-Ha-h])\s*[—–-]\s*(.+)$", tail, re.DOTALL)
        if split:
            answer_part, explanation = split.group(1), split.group(2).strip()
        else:
            answer_part, explanation = tail, ""
    key = re.match(r"^([A-Ha-h])(?:\b|\s|[.)])", answer_part)
    answer = key.group(1).upper() if key else answer_part.strip().rstrip(".")
    return answer, explanation


def _extract_options(lines: list[str]) -> list[str]:
    """Extract labelled choices, excluding answer and explanation metadata."""
    combined = "\n".join(line.strip() for line in lines if line.strip())
    # Flattened PDF text sometimes repeats every choice label: "A. A. Text".
    # Collapse that duplicate before validating the A-to-H label sequence.
    combined = re.sub(
        r"(?<![A-Za-z0-9])([A-Ha-h])[.)]\s+\(?\1\)?[.)]\s+",
        r"\1. ",
        combined,
    )
    matches = list(_INLINE_OPTION.finditer(combined))
    if len(matches) < 2:
        return []

    labels = [match.group(1).upper() for match in matches]
    positions = [ord(label) for label in labels]
    if any(current <= previous for previous, current in itertools.pairwise(positions)):
        return []

    options: list[str] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(combined)
        # The label is represented separately by the Creator UI. Return only
        # choice content so the consumer does not render "A. A. ..." twice.
        option = _clean_option(combined[match.end():end])
        if option:
            options.append(option)
    return options


def _extract_unlabelled_options(text: str) -> tuple[str, list[str]]:
    """Infer flattened imperative choices only when several strong boundaries agree.

    This deliberately handles a narrow, high-signal shape: a question ending in
    '?' followed by at least two separately capitalized imperative alternatives.
    The original source blocks remain untouched for provenance and review.
    """
    question_end = text.find("?")
    if question_end < 0:
        return text, []
    tail = text[question_end + 1:]
    matches = list(_UNLABELLED_OPTION_START.finditer(tail))
    if len(matches) < 2 or len(matches) > 8:
        return text, []

    starts = [question_end + 1 + match.start() for match in matches]
    if any(start <= question_end for start in starts):
        return text, []
    options: list[str] = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(text)
        option = _clean_option(text[start:end])
        if len(option.split()) < 3:
            return text, []
        options.append(option)
    stem = text[:starts[0]].rstrip()
    if not stem.endswith("?"):
        return text, []
    return stem, options


def _structured_question_from_tables(units: tuple[SourceUnit, ...]) -> dict[str, Any] | None:
    """Map explicit tabular question columns without flattening cells into the stem."""
    for unit in units:
        for metadata, _ in _block_text(unit):
            attributes = metadata.get("attributes")
            if not isinstance(attributes, dict):
                continue
            headers = attributes.get("headers")
            rows = attributes.get("rows")
            # CSV source units carry one data row in values; tables may carry rows.
            values = attributes.get("values")
            if isinstance(values, (list, tuple)):
                rows = [values]
            if not isinstance(headers, (list, tuple)) or not isinstance(rows, (list, tuple)):
                continue
            normalized = [
                re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()
                for value in headers
            ]
            def find_column(*aliases: str, _headers: list[str] = normalized) -> int | None:
                wanted = {re.sub(r"[^a-z0-9]+", " ", item.casefold()).strip() for item in aliases}
                return next((i for i, name in enumerate(_headers) if name in wanted), None)
            question_index = find_column("question", "question text", "prompt", "question stem")
            if question_index is None:
                continue
            option_indexes = []
            for label in "abcdefgh":
                index = find_column(f"option {label}", f"option{label}", f"choice {label}", f"choice{label}")
                if index is not None:
                    option_indexes.append((label.upper(), index))
            answer_index = find_column("correct answer", "correct option", "answer key", "answer", "correct")
            explanation_index = find_column("explanation", "solution", "rationale")
            topic_index = find_column("topic", "subject", "category")
            for row in rows:
                if not isinstance(row, (list, tuple)):
                    continue
                def cell(index: int | None, _row: list[Any] | tuple[Any, ...] = row) -> str:
                    return str(_row[index]).strip() if index is not None and index < len(_row) and _row[index] is not None else ""
                stem = cell(question_index)
                if stem:
                    answer = cell(answer_index)
                    return {
                        "text": stem,
                        "options": [{"label": label, "text": cell(index)} for label, index in option_indexes if cell(index)],
                        "answers": [answer] if answer else [],
                        "explanations": [cell(explanation_index)] if cell(explanation_index) else [],
                        "topic": cell(topic_index),
                        "source_row": list(row),
                        "source_headers": list(headers),
                    }
    return None


def _record_payload(units: tuple[SourceUnit, ...], ordinal: int, confidence: str) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = []
    text_parts: list[str] = []
    visual_ids: list[str] = []
    images: list[dict[str, Any]] = []
    seen_images: set[str] = set()
    for unit in units:
        for metadata, text in _block_text(unit):
            if metadata.get("kind") in {"image", "visual", "composite"} and _is_decorative_visual(metadata):
                continue
            blocks.append({**metadata, "text": text})
            if text:
                text_parts.append(text)
            if metadata["kind"] in {"image", "visual", "composite"}:
                visual_ids.append(metadata["asset_id"] or metadata["block_id"])
        # Attach only assets explicitly referenced by visual blocks in this
        # record. A page may contain several unrelated embedded images; copying
        # every page image into every question creates false associations.
        referenced_asset_ids = {
            str(metadata.get("asset_id") or metadata.get("block_id"))
            for metadata, _ in _block_text(unit)
            if metadata.get("kind") in {"image", "visual", "composite"}
            and not _is_decorative_visual(metadata)
            and (metadata.get("asset_id") or metadata.get("block_id"))
        }
        if confidence == "page_visual_candidate":
            referenced_asset_ids.update(
                str(image.get("id") or image.get("asset_id") or "")
                for image in unit.extraction.images
                if image.get("id") or image.get("asset_id")
            )
        for image in unit.extraction.images:
            image_id = str(image.get("id") or image.get("asset_id") or "")
            if image_id and image_id in referenced_asset_ids and image_id not in seen_images:
                encoded = str(image.get("data_base64") or "")
                try:
                    image_bytes = base64.b64decode(encoded, validate=True)
                except (binascii.Error, ValueError):
                    continue
                if not image_bytes:
                    continue
                # Asset identity, not byte equality, determines duplication:
                # separate page assets can legitimately contain identical bytes.
                seen_images.add(image_id)
                images.append({
                    **image,
                    "id": image_id,
                    "source_page": unit.location.get("page_number"),
                })
                if confidence == "page_visual_candidate" and not any(
                    str(block.get("asset_id") or block.get("block_id") or "") == image_id
                    for block in blocks
                ):
                    visual_ids.append(image_id)
                    blocks.append({
                        "block_id": image_id,
                        "kind": "visual",
                        "source": {
                            "page_number": unit.location.get("page_number"),
                            "source_region": image.get("source_region"),
                            "bounding_box": image.get("bounding_box"),
                        },
                        "asset_id": image_id,
                        "attributes": {
                            "semantic_role": "question_visual",
                            "candidate_origin": "linked_page_asset",
                            "requires_human_review": True,
                        },
                        "text": "",
                    })

    _reconstruct_cross_page_visuals(units, images, blocks, visual_ids)

    lines = [line.strip() for part in text_parts for line in part.splitlines() if line.strip()]
    raw_text = "\n".join(text_parts)
    answer, inline_explanation = _extract_answer_and_explanation(raw_text)
    content_text = _ANSWER_MARKER.split(raw_text, maxsplit=1)[0].rstrip()
    content_lines = [line.strip() for line in content_text.splitlines() if line.strip()]
    structured = _structured_question_from_tables(units)
    options = _extract_options(content_lines)
    question_text = content_text
    if structured is not None:
        question_text = structured["text"]
        options = structured["options"]
        answers = structured["answers"]
        explanations = structured["explanations"]
    else:
        if options:
            first_option = _INLINE_OPTION.search(content_text)
            if first_option:
                question_text = content_text[:first_option.start()].rstrip()
        else:
            question_text, options = _extract_unlabelled_options(content_text)
        answers = [answer] if answer else []
        explanations = (
            [inline_explanation] if inline_explanation
            else [line.split(":", 1)[1].strip() for line in lines
                  if _EXPLANATION_LINE.match(line) and ":" in line]
        )
    review_reasons: list[str] = []
    if options and not _extract_options(lines):
        review_reasons.append(
            "Unlabelled choices were inferred from flattened text; verify their boundaries."
        )
    if not options:
        review_reasons.append("No option group was confidently identified.")
    if not answers:
        review_reasons.append("No explicit answer marker was identified.")
    if len(answers) > 1:
        review_reasons.append("Multiple answer markers were found.")
    representation = (
        "combined" if lines and images
        else "text" if lines
        else "visual_only" if images
        else "unclassified"
    )
    if representation == "visual_only":
        review_reasons.append(
            "Visual-only question candidate: original image retained; human interpretation required."
        )
    return {
        "record_type": "question",
        "representation": representation,
        "ordinal": ordinal,
        "text": question_text,
        "topic": structured["topic"] if structured is not None else "",
        "source_row": structured["source_row"] if structured is not None else None,
        "source_headers": structured["source_headers"] if structured is not None else [],
        "blocks": blocks,
        "source_units": [
            {"unit_id": unit.unit_id, "source_kind": unit.source_kind, "location": unit.location}
            for unit in units
        ],
        "visual_asset_ids": visual_ids,
        "images": images,
        "options": options,
        "answers": answers,
        "explanations": explanations,
        "requires_human_review": bool(review_reasons),
        "review_reasons": review_reasons,
        "boundary_confidence": confidence,
    }


def detect_question_boundaries(units: tuple[SourceUnit, ...]) -> tuple[RecordBoundary, ...]:
    """Emit questions confirmed by a following text or standalone visual start."""
    starts: list[tuple[int, str]] = []
    text_question_already_started = False
    text_context_pages = _text_context_pages(units)
    for index, unit in enumerate(units):
        marker = _question_start(unit, text_context_pages)
        if marker is None:
            continue
        has_text_marker = any(
            _marker_in_text(text) is not None
            for _, text in _block_text(unit)
            if text.strip()
        )
        if has_text_marker:
            # An unnumbered directive such as "Choose one option" commonly
            # continues the active question rather than starting another one.
            # Keep it with the current record; a following interrogative or
            # explicit numbered marker can still confirm the next boundary.
            is_unnumbered_directive = marker[0] == "0" and not any(
                line.strip().endswith("?")
                for line in next(
                    (text for _, text in _block_text(unit) if text.strip()), ""
                ).splitlines()
            )
            if not (text_question_already_started and is_unnumbered_directive):
                starts.append((index, marker[0]))
            text_question_already_started = True
        elif not text_question_already_started:
            # A visual-only block can begin a review candidate. Once a
            # numbered textual question is underway, following visuals belong
            # to that question unless another explicit text boundary appears.
            starts.append((index, marker[0]))
    boundaries: list[RecordBoundary] = []
    for ordinal, ((start, _), (next_start, _)) in enumerate(itertools.pairwise(starts), start=1):
        if next_start > start:
            record_units = units[start:next_start]
            boundaries.append(RecordBoundary(
                record_id=_stable_record_id(record_units),
                payload=_record_payload(
                    record_units, ordinal, "confirmed_by_following_question"
                ),
                consumed_unit_count=next_start,
            ))
    return tuple(boundaries)


def finalize_question_record(units: tuple[SourceUnit, ...]) -> RecordBoundary | None:
    """At EOF, emit the trailing question only when a numbered start exists."""
    if not units:
        return None
    text_context_pages = _text_context_pages(units)
    if not any(_question_start(unit, text_context_pages) for unit in units):
        return None
    marker = next(
        (
            found for unit in units
            if (found := _question_start(unit, text_context_pages)) is not None
        ),
        None,
    )
    if marker is None:
        return None
    return RecordBoundary(
        record_id=_stable_record_id(units),
        payload=_record_payload(units, 1, "finalized_at_end_of_document"),
        consumed_unit_count=len(units),
    )
class QuestionBoundaryPolicy:
    """Restartable question adapter with bounded page-level visual context.

    Only compact boundary state is retained. Full source units and image bytes
    stay in the disk spool until one logical record is complete.
    """

    def __init__(self, next_ordinal: int = 1) -> None:
        self._next_ordinal = max(1, int(next_ordinal))
        self._active_record_id: str | None = None
        self._active_start_unit_id: str | None = None
        self._active_unit_count = 0
        self._active_ordinal = 0
        self._active_visual_only = False
        self._active_page_candidate = False
        self._page_number: int | None = None
        self._page_unit_count = 0
        self._page_has_text = False
        self._page_visual_count = 0
        self._page_visual_unit_id: str | None = None
        self._page_visual_record_id: str | None = None
        self._page_visual_offset = 0
        self._page_visual_valid = False
        self._page_first_unit_id: str | None = None
        self._page_text_characters = 0
        self._page_asset_ids: set[str] = set()
        self._page_assets_valid = True

    @staticmethod
    def _page_of(unit: SourceUnit) -> int | None:
        page = unit.location.get("page_number")
        if page is not None:
            return int(page)
        for block in unit.extraction.blocks:
            if block.source.page_number is not None:
                return int(block.source.page_number)
        return None

    @staticmethod
    def _text_marker(unit: SourceUnit) -> tuple[str, str] | None:
        for metadata, text in _block_text(unit):
            marker = _marker_in_text(text)
            if marker is not None:
                return marker
            attributes = metadata.get("attributes")
            if not isinstance(attributes, dict):
                continue
            candidates: list[Any] = []
            for key in ("values", "rows"):
                values = attributes.get(key)
                if isinstance(values, (list, tuple)):
                    if key == "rows":
                        candidates.extend(
                            value for row in values if isinstance(row, (list, tuple))
                            for value in row
                        )
                    else:
                        candidates.extend(values)
            table = attributes.get("table_structure")
            if isinstance(table, dict) and isinstance(table.get("cells"), list):
                candidates.extend(
                    cell.get("text", "") for cell in table["cells"]
                    if isinstance(cell, dict)
                )
            for value in candidates:
                marker = _marker_in_text(str(value or ""))
                if marker is not None:
                    return marker
        return None

    @staticmethod
    def _explicit_visual(unit: SourceUnit) -> bool:
        for metadata, _ in _block_text(unit):
            if metadata.get("kind") not in {"image", "visual", "composite"}:
                continue
            if _is_decorative_visual(metadata):
                continue
            attributes = metadata.get("attributes")
            values = attributes if isinstance(attributes, dict) else {}
            role = next((
                values.get(key) for key in
                ("role", "semantic_role", "content_role", "classification", "artifact_role")
                if isinstance(values.get(key), str)
            ), "")
            normalized = str(role).strip().casefold().replace("-", "_").replace(" ", "_")
            if normalized in {
                "question", "question_visual", "visual_question", "puzzle_question",
            }:
                return True
        return False

    @staticmethod
    def _valid_visual_unit(unit: SourceUnit) -> bool:
        visuals = [
            metadata for metadata, _ in _block_text(unit)
            if metadata.get("kind") in {"image", "visual", "composite"}
            and not _is_decorative_visual(metadata)
        ]
        if not visuals:
            return False
        available = {
            str(image.get("id") or "")
            for image in unit.extraction.images
            if image.get("data_base64")
        }
        return all(
            str(metadata.get("asset_id") or metadata.get("block_id")) in available
            for metadata in visuals
        )

    @classmethod
    def _valid_single_visual(cls, unit: SourceUnit) -> bool:
        visuals = [
            metadata for metadata, _ in _block_text(unit)
            if metadata.get("kind") in {"image", "visual", "composite"}
            and not _is_decorative_visual(metadata)
        ]
        return len(visuals) == 1 and len(unit.extraction.images) == 1 and cls._valid_visual_unit(unit)

    def _reset_page(self, page: int | None) -> None:
        self._page_number = page
        self._page_unit_count = 0
        self._page_has_text = False
        self._page_text_characters = 0
        self._page_asset_ids = set()
        self._page_assets_valid = True
        self._page_visual_count = 0
        self._page_visual_unit_id = None
        self._page_visual_record_id = None
        self._page_visual_offset = 0
        self._page_visual_valid = False
        self._page_first_unit_id = None

    def _page_is_visual_candidate(self) -> bool:
        # Image-heavy puzzle layouts often contain small labels, numbers and
        # incidental OCR/text fragments. Requiring a completely text-free page
        # silently loses those questions. Promote a page as one reviewable
        # visual-first candidate when several original visuals are present,
        # all assets are available, and accompanying text remains sparse.
        # A backend may link image assets to text blocks without exposing
        # standalone image ContentBlocks. Count the actual page assets as well.
        standalone_visual_candidate = self._page_visual_count >= 3
        linked_asset_candidate = self._page_visual_count == 0 and bool(self._page_asset_ids)
        assets_valid = self._page_visual_valid if self._page_visual_count else self._page_assets_valid
        return (
            self._page_number is not None
            and (standalone_visual_candidate or linked_asset_candidate)
            and assets_valid
            and self._page_text_characters <= 500
        )

    def _finish_page(self, *, close_visual_record: bool = True) -> RecordBoundary | None:
        # First close a visual candidate from the preceding page. This keeps
        # adjacent image-heavy pages independently reviewable instead of
        # accumulating an entire illustrated PDF into one pending record.
        if (close_visual_record and self._active_record_id is not None
                and self._active_visual_only and self._active_page_candidate):
            boundary = RecordBoundary(
                record_id=self._active_record_id,
                payload={
                    "ordinal": self._active_ordinal,
                    "boundary_confidence": "page_visual_candidate",
                },
                consumed_unit_count=self._active_unit_count,
            )
            self._active_record_id = None
            self._active_start_unit_id = None
            self._active_unit_count = 0
            self._active_ordinal = 0
            self._active_visual_only = False
            self._active_page_candidate = False
            return boundary

        # Infer an unlabelled visual-first record only after seeing the whole
        # page. Keep sparse labels and incidental text with the original images.
        if (
            self._active_record_id is None
            and self._page_is_visual_candidate()
            and self._page_first_unit_id is not None
        ):
            self._active_record_id = self._page_visual_record_id or _stable_record_id(())
            self._active_start_unit_id = self._page_first_unit_id
            self._active_unit_count = self._page_unit_count
            self._active_ordinal = self._next_ordinal
            self._next_ordinal += 1
            self._active_visual_only = True
            self._active_page_candidate = True
            if close_visual_record:
                boundary = RecordBoundary(
                    record_id=self._active_record_id,
                    payload={
                        "ordinal": self._active_ordinal,
                        "boundary_confidence": "page_visual_candidate",
                    },
                    consumed_unit_count=self._active_unit_count,
                )
                self._active_record_id = None
                self._active_start_unit_id = None
                self._active_unit_count = 0
                self._active_ordinal = 0
                self._active_visual_only = False
                self._active_page_candidate = False
                return boundary

        # Preserve the original single-image visual-only behavior.
        if (
            self._active_record_id is None
            and self._page_number is not None
            and not self._page_has_text
            and self._page_visual_count == 1
            and self._page_visual_valid
            and self._page_visual_unit_id is not None
            and self._page_visual_record_id is not None
        ):
            self._active_record_id = self._page_visual_record_id
            self._active_start_unit_id = self._page_visual_unit_id
            self._active_unit_count = self._page_unit_count - self._page_visual_offset
            self._active_ordinal = self._next_ordinal
            self._next_ordinal += 1
            self._active_visual_only = True
            self._active_page_candidate = False
            # Preserve the established cross-page behavior for a single
            # text-free visual; only dense multi-visual pages are page-scoped.
        return None

    @property
    def pending_record_start_unit_id(self) -> str | None:
        if self._active_start_unit_id is not None:
            return self._active_start_unit_id
        if (
            self._page_visual_count == 1
            and self._page_visual_valid
            and not self._page_has_text
        ):
            return self._page_visual_unit_id
        return None

    @staticmethod
    def _cross_page_association_pages(unit: SourceUnit) -> tuple[int, ...]:
        if unit.source_kind not in {
            "cross_page_visual_composite",
            "cross_page_visual_review",
        }:
            return ()
        raw_pages = unit.location.get("source_pages")
        if not isinstance(raw_pages, (list, tuple)):
            return ()
        try:
            pages = tuple(dict.fromkeys(int(value) for value in raw_pages))
        except (TypeError, ValueError):
            return ()
        return pages if len(pages) >= 2 else ()

    def feed(self, unit: SourceUnit) -> tuple[RecordBoundary, ...]:
        # Each CSV data row is one structured record, independent of numbering.
        if unit.source_kind == "csv_row":
            ordinal = self._next_ordinal
            self._next_ordinal += 1
            return (RecordBoundary(
                record_id=_stable_record_id((unit,)),
                payload={"ordinal": ordinal, "boundary_confidence": "explicit_structured_row"},
                consumed_unit_count=1,
            ),)
        page = self._page_of(unit)
        association_pages = self._cross_page_association_pages(unit)
        has_visual_record = (
            self._active_record_id is not None and self._active_visual_only
        ) or self._page_is_visual_candidate()
        cross_page_continuation = bool(
            page is not None
            and self._page_number is not None
            and self._page_number in association_pages
            and page in association_pages
            and has_visual_record
        )
        page_boundary: RecordBoundary | None = None
        if self._page_number is not None and page is not None and page != self._page_number:
            page_boundary = self._finish_page(
                close_visual_record=not cross_page_continuation
            )
            self._reset_page(page)
        elif self._page_number is None:
            self._reset_page(page)
        boundaries: tuple[RecordBoundary, ...] = (page_boundary,) if page_boundary is not None else ()

        if self._page_unit_count == 0:
            self._page_first_unit_id = unit.unit_id
            # Seed a stable page candidate identity even when the adapter links
            # image assets to text blocks and emits no standalone visual block.
            # A later standalone visual may replace this with its own identity.
            self._page_visual_record_id = _stable_record_id((unit,))
        text_marker = self._text_marker(unit)
        explicit_visual = self._explicit_visual(unit)
        if cross_page_continuation:
            explicit_visual = False
        if text_marker is not None:
            record_id = _stable_record_id((unit,))
            ordinal = self._next_ordinal
            self._next_ordinal += 1
            if self._active_record_id is not None:
                boundaries = (RecordBoundary(
                    record_id=self._active_record_id,
                    payload={
                        "ordinal": self._active_ordinal,
                        "boundary_confidence": "confirmed_by_following_question",
                    },
                    consumed_unit_count=self._active_unit_count,
                ),)
            self._active_record_id = record_id
            self._active_start_unit_id = unit.unit_id
            self._active_unit_count = 1
            self._active_ordinal = ordinal
            self._active_visual_only = False
            self._active_page_candidate = False
        elif explicit_visual:
            if self._active_record_id is None or self._active_visual_only:
                record_id = _stable_record_id((unit,))
                if self._active_record_id is not None:
                    boundaries = (RecordBoundary(
                        record_id=self._active_record_id,
                        payload={
                            "ordinal": self._active_ordinal,
                            "boundary_confidence": "confirmed_by_following_question",
                        },
                        consumed_unit_count=self._active_unit_count,
                    ),)
                page_ordinal = self._next_ordinal
                self._next_ordinal += 1
                self._active_record_id = record_id
                self._active_start_unit_id = unit.unit_id
                self._active_unit_count = 1
                self._active_ordinal = page_ordinal
                self._active_visual_only = True
                self._active_page_candidate = False
            else:
                self._active_unit_count += 1
        elif self._active_record_id is not None:
            self._active_unit_count += 1

        self._page_unit_count += 1
        for image in unit.extraction.images:
            image_id = str(image.get("id") or image.get("asset_id") or "")
            encoded = str(image.get("data_base64") or "")
            if image_id and encoded:
                self._page_asset_ids.add(image_id)
                try:
                    self._page_assets_valid = self._page_assets_valid and bool(
                        base64.b64decode(encoded, validate=True)
                    )
                except (binascii.Error, ValueError):
                    self._page_assets_valid = False
        for metadata, text in _block_text(unit):
            if text.strip():
                self._page_has_text = True
                self._page_text_characters += len(text.strip())
            if metadata.get("kind") in {"image", "visual", "composite"} and not _is_decorative_visual(metadata):
                # Ignore non-renderable cross-page stubs. Original image assets remain
                # attached to their page source units.
                if not self._valid_visual_unit(unit):
                    continue
                self._page_visual_count += 1
                if self._page_visual_count == 1:
                    self._page_visual_unit_id = unit.unit_id
                    self._page_visual_record_id = _stable_record_id((unit,))
                    self._page_visual_offset = self._page_unit_count - 1
                    self._page_visual_valid = self._valid_visual_unit(unit)
                else:
                    self._page_visual_valid = self._page_visual_valid and self._valid_visual_unit(unit)
        return boundaries

    def finish(self) -> RecordBoundary | None:
        self._finish_page(close_visual_record=False)
        if self._active_record_id is None or self._active_unit_count == 0:
            return None
        return RecordBoundary(
            record_id=self._active_record_id,
            payload={
                "ordinal": self._active_ordinal,
                "boundary_confidence": "finalized_at_end_of_document",
            },
            consumed_unit_count=self._active_unit_count,
        )

    def build_payload(self, units, boundary: RecordBoundary) -> dict[str, Any]:
        """Rebuild one completed record from its spool, retaining source images."""
        return _record_payload(
            tuple(units),
            int(boundary.payload.get("ordinal", self._active_ordinal)),
            str(boundary.payload.get(
                "boundary_confidence", "finalized_at_end_of_document"
            )),
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "next_ordinal": self._next_ordinal,
            "active_record_id": self._active_record_id,
            "active_start_unit_id": self._active_start_unit_id,
            "active_unit_count": self._active_unit_count,
            "active_ordinal": self._active_ordinal,
            "active_visual_only": self._active_visual_only,
            "active_page_candidate": self._active_page_candidate,
            "page_number": self._page_number,
            "page_unit_count": self._page_unit_count,
            "page_has_text": self._page_has_text,
            "page_visual_count": self._page_visual_count,
            "page_visual_unit_id": self._page_visual_unit_id,
            "page_visual_record_id": self._page_visual_record_id,
            "page_visual_offset": self._page_visual_offset,
            "page_visual_valid": self._page_visual_valid,
            "page_first_unit_id": self._page_first_unit_id,
            "page_text_characters": self._page_text_characters,
            "page_asset_ids": sorted(self._page_asset_ids),
            "page_assets_valid": self._page_assets_valid,
        }

    def restore(self, state: dict[str, Any]) -> None:
        self._active_record_id = state.get("active_record_id")
        self._active_start_unit_id = state.get("active_start_unit_id")
        self._active_unit_count = int(state.get("active_unit_count", 0))
        self._active_ordinal = int(state.get("active_ordinal", 0))
        self._active_visual_only = bool(state.get("active_visual_only", False))
        self._active_page_candidate = bool(state.get("active_page_candidate", False))
        self._page_number = state.get("page_number")
        self._page_unit_count = int(state.get("page_unit_count", 0))
        self._page_has_text = bool(state.get("page_has_text", False))
        self._page_visual_count = int(state.get("page_visual_count", 0))
        self._page_visual_unit_id = state.get("page_visual_unit_id")
        self._page_visual_record_id = state.get("page_visual_record_id")
        self._page_visual_offset = int(state.get("page_visual_offset", 0))
        self._page_visual_valid = bool(state.get("page_visual_valid", False))
        self._page_first_unit_id = state.get("page_first_unit_id")
        self._page_text_characters = int(state.get("page_text_characters", 0))
        self._page_asset_ids = set(state.get("page_asset_ids", []))
        self._page_assets_valid = bool(state.get("page_assets_valid", True))
        fallback_next = self._active_ordinal + (1 if self._active_record_id is not None else 0)
        self._next_ordinal = max(
            self._next_ordinal,
            int(state.get("next_ordinal", fallback_next)),
        )
