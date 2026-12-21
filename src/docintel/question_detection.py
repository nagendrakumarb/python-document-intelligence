"""Conservative question-boundary detection over ordered document source units.

A question is dispatched only after a later question start confirms its end.
Source blocks, locations, and visual assets remain attached to the record.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from docintel.record_assembler import RecordBoundary
from docintel.source_units import SourceUnit

_QUESTION_START = re.compile(
    r"^\\s*(?:(?:question|q)\\s*)?(\\d{1,4})\\s*[.)/:\\-]\\s*(.*)$",
    re.IGNORECASE,
)
_OPTION_LINE = re.compile(r"^\\s*(?:\\(?[A-Da-d]\\)?[.)]|[A-Da-d][.)])\\s+")
_ANSWER_LINE = re.compile(r"^\\s*(?:correct\\s+answer|answer|ans)\\s*[:.)\\-]", re.IGNORECASE)
_EXPLANATION_LINE = re.compile(r"^\\s*(?:explanation|solution|reason)\\s*[:.)\\-]", re.IGNORECASE)


def _block_text(unit: SourceUnit) -> list[tuple[dict[str, Any], str]]:
    """Return text-bearing blocks and OCR observations without detaching visuals."""
    found: list[tuple[dict[str, Any], str]] = []
    for block in unit.extraction.blocks:
        text = block.text or ""
        if block.text_observations:
            observed = "\\n".join(item.text for item in block.text_observations)
            text = "\\n".join(part for part in (text, observed) if part)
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
    return found


def _question_start(unit: SourceUnit) -> tuple[str, str] | None:
    for _metadata, text in _block_text(unit):
        for line in text.splitlines():
            match = _QUESTION_START.match(line)
            if match:
                return match.group(1), match.group(2).strip()
    return None


def _stable_record_id(units: tuple[SourceUnit, ...], ordinal: int) -> str:
    first = units[0]
    source = first.extraction.metadata.source_path
    location = repr(sorted(first.location.items()))
    raw = f"{source}|{first.unit_id}|{location}|{ordinal}"
    return "question-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _record_payload(units: tuple[SourceUnit, ...], ordinal: int) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = []
    text_parts: list[str] = []
    visual_ids: list[str] = []
    for unit in units:
        for metadata, text in _block_text(unit):
            blocks.append({**metadata, "text": text})
            text_parts.append(text)
            if metadata["kind"] in {"image", "visual", "composite"}:
                visual_ids.append(metadata["asset_id"] or metadata["block_id"])

    lines = [line.strip() for part in text_parts for line in part.splitlines() if line.strip()]
    options: list[str] = []
    answers: list[str] = []
    explanations: list[str] = []
    for line in lines:
        if _OPTION_LINE.match(line):
            options.append(line)
        elif _ANSWER_LINE.match(line):
            answers.append(line)
        elif _EXPLANATION_LINE.match(line):
            explanations.append(line)

    review_reasons: list[str] = []
    if not options:
        review_reasons.append("No option group was confidently identified.")
    if not answers:
        review_reasons.append("No explicit answer marker was identified.")
    if len(answers) > 1:
        review_reasons.append("Multiple answer markers were found.")

    return {
        "record_type": "question",
        "ordinal": ordinal,
        "text": "\\n".join(text_parts),
        "blocks": blocks,
        "source_units": [
            {
                "unit_id": unit.unit_id,
                "source_kind": unit.source_kind,
                "location": unit.location,
            }
            for unit in units
        ],
        "visual_asset_ids": visual_ids,
        "options": options,
        "answers": answers,
        "explanations": explanations,
        "requires_human_review": bool(review_reasons),
        "review_reasons": review_reasons,
        "boundary_confidence": "confirmed_by_following_question",
    }


def detect_question_boundaries(
    units: tuple[SourceUnit, ...],
) -> tuple[RecordBoundary, ...]:
    """Identify completed questions; the final open question remains pending.

    The source adapters emit ordered paragraph/content-block units. A numbered
    question marker in a new unit closes the preceding question. Option labels
    such as A), B), C), and D) are not treated as question starts.
    """
    starts: list[tuple[int, str]] = []
    for index, unit in enumerate(units):
        marker = _question_start(unit)
        if marker is not None:
            starts.append((index, marker[0]))

    if len(starts) < 2:
        return ()

    boundaries: list[RecordBoundary] = []
    for start_index, (unit_position, _number) in enumerate(starts[:-1]):
        next_position = starts[start_index + 1][0]
        if next_position <= unit_position:
            continue
        record_units = units[unit_position:next_position]
        ordinal = start_index + 1
        boundaries.append(RecordBoundary(
            record_id=_stable_record_id(record_units, ordinal),
            payload=_record_payload(record_units, ordinal),
            consumed_unit_count=next_position,
        ))
    return tuple(boundaries)
