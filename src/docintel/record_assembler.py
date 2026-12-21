"""Domain-neutral assembly of source units into complete logical records.

The assembler does not assume that a page, slide, worksheet, or paragraph is
itself a record. A caller supplies a boundary policy that decides when the
accumulated content is complete and safe to hand to the record handler.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from docintel.record_pipeline import RecordTask
from docintel.source_units import SourceUnit


@dataclass(frozen=True, slots=True)
class RecordBoundary:
    """A completed record boundary identified by a format/domain policy."""

    record_id: str
    payload: dict[str, Any]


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
            # The detector returns boundaries in source order. It must include
            # the consumed unit count so cross-page records are unambiguous.
            boundary = boundaries[0]
            consumed = boundary.payload.get("_consumed_unit_count")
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
                    payload={
                        key: value for key, value in boundary.payload.items()
                        if key != "_consumed_unit_count"
                    },
                    next_unit_index=consumed_units[-1].index + 1,
                )
            )
        return tuple(tasks)

    def pending_state(self) -> dict[str, Any]:
        """Return a JSON-friendly description for durable pause/resume."""
        return {
            "unit_ids": [unit.unit_id for unit in self._pending_units],
            "next_unit_index": self._next_unit_index,
        }
