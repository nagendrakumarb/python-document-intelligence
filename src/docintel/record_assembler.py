"""Domain-neutral assembly of source units into complete logical records.

The assembler does not assume that a page, slide, worksheet, or paragraph is
itself a record. A caller supplies a boundary policy that decides when the
accumulated content is complete and safe to hand to the record handler.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from docintel.checkpoint import extraction_from_dict
from docintel.record_pipeline import RecordTask
from docintel.source_units import SourceUnit


@dataclass(frozen=True, slots=True)
class RecordBoundary:
    """A completed record boundary identified by a format/domain policy."""

    record_id: str
    payload: dict[str, Any]
    consumed_unit_count: int


BoundaryDetector = Callable[[tuple[SourceUnit, ...]], Iterable[RecordBoundary]]


class IncrementalRecordAssembler:
    """Retain unfinished source context and emit only confirmed complete records."""

    def __init__(
        self,
        boundary_detector: BoundaryDetector,
        *,
        pending_units: tuple[SourceUnit, ...] = (),
        next_unit_index: int = 0,
    ) -> None:
        self._boundary_detector = boundary_detector
        self._pending_units = list(pending_units)
        self._next_unit_index = next_unit_index

    @property
    def pending_units(self) -> tuple[SourceUnit, ...]:
        return tuple(self._pending_units)

    @property
    def next_unit_index(self) -> int:
        return self._next_unit_index

    def add(self, unit: SourceUnit) -> tuple[RecordTask, ...]:
        """Add one source unit and return any records now known to be complete.

        A detector may emit one or more boundaries. Each emitted record consumes
        the pending units up to that boundary. Any trailing units remain pending
        for continuation on a later page/unit.
        """
        if unit.index < self._next_unit_index:
            raise ValueError("Source units must be supplied in increasing index order.")
        self._pending_units.append(unit)
        self._next_unit_index = unit.index + 1
        tasks: list[RecordTask] = []

        while self._pending_units:
            snapshot = tuple(self._pending_units)
            boundaries = tuple(self._boundary_detector(snapshot))
            if not boundaries:
                break
            # The detector returns boundaries in source order and explicitly
            # identifies how many leading source units belong to the record.
            boundary = boundaries[0]
            consumed = boundary.consumed_unit_count
            if not isinstance(consumed, int) or not 1 <= consumed <= len(snapshot):
                raise ValueError(
                    "Boundary payload must include a valid _consumed_unit_count."
                )
            consumed_units = self._pending_units[:consumed]
            del self._pending_units[:consumed]
            tasks.append(
                RecordTask(
                    record_id=boundary.record_id,
                    unit_ids=tuple(item.unit_id for item in consumed_units),
                    payload=boundary.payload,
                    next_unit_index=consumed_units[-1].index + 1,
                )
            )
        return tuple(tasks)

    def pending_state(self) -> dict[str, Any]:
        """Serialize unfinished source units for durable pause/resume."""
        return {
            "units": [
                {
                    "unit_id": unit.unit_id,
                    "index": unit.index,
                    "source_kind": unit.source_kind,
                    "location": unit.location,
                    "extraction": unit.extraction.to_dict(),
                }
                for unit in self._pending_units
            ],
            "next_unit_index": self._next_unit_index,
        }

    @classmethod
    def from_pending_state(
        cls,
        boundary_detector: BoundaryDetector,
        state: dict[str, Any] | None,
    ) -> "IncrementalRecordAssembler":
        """Restore unfinished units after validating their serialized shape."""
        if not state:
            return cls(boundary_detector)
        raw_units = state.get("units", [])
        if not isinstance(raw_units, list):
            raise ValueError("Pending assembler state must contain a units list.")
        units: list[SourceUnit] = []
        for item in raw_units:
            if not isinstance(item, dict) or not isinstance(item.get("extraction"), dict):
                raise ValueError("Pending source unit is malformed.")
            units.append(
                SourceUnit(
                    unit_id=str(item["unit_id"]),
                    index=int(item["index"]),
                    source_kind=str(item["source_kind"]),
                    location=dict(item.get("location") or {}),
                    extraction=extraction_from_dict(item["extraction"]),
                )
            )
        next_index = int(state.get("next_unit_index", 0))
        if units and next_index <= units[-1].index:
            raise ValueError("Pending assembler next_unit_index is inconsistent.")
        return cls(
            boundary_detector,
            pending_units=tuple(units),
            next_unit_index=next_index,
        )
