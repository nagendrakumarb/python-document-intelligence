"""Domain-neutral assembly of source units into complete logical records.

The assembler does not assume that a page, slide, worksheet, or paragraph is
itself a record. A caller supplies a boundary policy that decides when the
accumulated content is complete and safe to hand to the record handler.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Protocol

from docintel.checkpoint import extraction_from_dict
from docintel.record_pipeline import RecordTask
from docintel.record_spool import RecordUnitSpool
from docintel.source_units import SourceUnit


@dataclass(frozen=True, slots=True)
class RecordBoundary:
    """A completed record boundary identified by a format/domain policy."""

    record_id: str
    payload: dict[str, Any]
    consumed_unit_count: int


BoundaryDetector = Callable[[tuple[SourceUnit, ...]], Iterable[RecordBoundary]]
BoundaryFinalizer = Callable[[tuple[SourceUnit, ...]], RecordBoundary | None]


class StatefulBoundaryPolicy(Protocol):
    """Generic per-unit boundary policy with compact, restartable state."""

    def feed(self, unit: SourceUnit) -> Iterable[RecordBoundary]:
        """Consume one source unit and report newly confirmed boundaries."""

    def finish(self) -> RecordBoundary | None:
        """Optionally confirm the trailing record at end of input."""

    def snapshot(self) -> dict[str, Any]:
        """Return JSON-serializable policy state for checkpointing."""

    def restore(self, state: dict[str, Any]) -> None:
        """Restore previously captured policy state."""




class IncrementalRecordAssembler:
    """Retain unfinished source context and emit only confirmed complete records."""

    def __init__(
        self,
        boundary_detector: BoundaryDetector,
        *,
        finalizer: BoundaryFinalizer | None = None,
        pending_units: tuple[SourceUnit, ...] = (),
        next_unit_index: int = 0,
        event_callback: Callable[[dict[str, Any]], Any] | None = None,
        spool: RecordUnitSpool | None = None,
    ) -> None:
        self._boundary_detector = boundary_detector
        self._stateful_policy = (
            boundary_detector
            if all(callable(getattr(boundary_detector, name, None))
                   for name in ("feed", "finish", "snapshot", "restore"))
            else None
        )
        self._finalizer = finalizer
        self._pending_units = list(pending_units)
        self._next_unit_index = next_unit_index
        self._last_unit_id: str | None = None
        self._event_callback = event_callback
        self._spool = spool
        self._pending_refs: list[tuple[str, int]] = []
        self._committed_spool_refs: list[tuple[str, int]] = []

    def _emit(self, stage: str, **details: Any) -> None:
        if self._event_callback is None:
            return
        try:
            self._event_callback({"stage": stage, **details})
        except Exception as exc:
            # Preserve the bridge stop signal; ignore only ordinary telemetry failures.
            if type(exc).__name__ == "_StopRequested":
                raise
            return

    @property
    def pending_units(self) -> tuple[SourceUnit, ...]:
        return tuple(self._pending_units)

    @property
    def pending_unit_count(self) -> int:
        return len(self._pending_refs) if self._spool is not None and self._stateful_policy is not None else len(self._pending_units)

    @property
    def pending_unit_ids(self) -> tuple[str, ...]:
        if self._spool is not None and self._stateful_policy is not None:
            return tuple(item[0] for item in self._pending_refs)
        return tuple(item.unit_id for item in self._pending_units)

    @property
    def next_unit_index(self) -> int:
        return self._next_unit_index

    def _tasks_from_boundaries(
        self, boundaries: Iterable[RecordBoundary]
    ) -> tuple[RecordTask, ...]:
        tasks: list[RecordTask] = []
        for boundary in boundaries:
            snapshot = tuple(self._pending_units)
            consumed = boundary.consumed_unit_count
            if not isinstance(consumed, int) or not 1 <= consumed <= len(snapshot):
                raise ValueError("Boundary must declare a valid consumed_unit_count.")
            consumed_units = self._pending_units[:consumed]
            del self._pending_units[:consumed]
            payload_builder = getattr(self._stateful_policy, "build_payload", None)
            payload = (
                payload_builder(iter(consumed_units), boundary)
                if self._stateful_policy is not None and callable(payload_builder)
                else boundary.payload
            )
            task = RecordTask(
                record_id=boundary.record_id,
                unit_ids=tuple(item.unit_id for item in consumed_units),
                payload=payload,
                next_unit_index=consumed_units[-1].index + 1,
            )
            tasks.append(task)
            self._emit(
                "record_boundary_emitted",
                record_id=task.record_id,
                unit_ids=list(task.unit_ids),
                consumed_unit_count=consumed,
                pending_unit_count=self.pending_unit_count,
            )
        return tuple(tasks)

    def add(self, unit: SourceUnit) -> tuple[RecordTask, ...]:
        """Add one source unit and return any records now known to be complete."""
        if unit.index < self._next_unit_index:
            details = {
                "unit_id": unit.unit_id,
                "incoming_index": unit.index,
                "expected_min_index": self._next_unit_index,
                "previous_unit_id": self._last_unit_id,
                "source_kind": unit.source_kind,
                "page_number": unit.location.get("page_number"),
                "fragment_ids": unit.location.get("fragment_ids"),
            }
            self._emit("source_unit_order_violation", **details)
            raise ValueError(f"Source units must be supplied in increasing index order. {details}")
        if self._stateful_policy is not None and self._spool is not None:
            self._spool.append(unit)
            self._pending_refs.append((unit.unit_id, unit.index))
        else:
            self._pending_units.append(unit)
        self._next_unit_index = unit.index + 1
        self._last_unit_id = unit.unit_id
        self._emit(
            "source_unit_accepted_by_assembler",
            unit_id=unit.unit_id,
            index=unit.index,
            page=unit.location.get("page_number", unit.location.get("page")),
            source_kind=unit.source_kind,
            pending_unit_count=self.pending_unit_count,
        )
        tasks: list[RecordTask] = []

        if self._stateful_policy is not None:
            boundaries = tuple(self._stateful_policy.feed(unit))
            if boundaries:
                if self._spool is not None:
                    if len(boundaries) != 1:
                        raise ValueError("A spooled policy may emit one boundary per source unit.")
                    boundary = boundaries[0]
                    consumed = boundary.consumed_unit_count
                    if not isinstance(consumed, int) or not 1 <= consumed <= len(self._pending_refs):
                        raise ValueError("A spooled boundary must consume a valid prefix of active units.")
                    refs = tuple(self._pending_refs[:consumed])
                    remaining_refs = tuple(self._pending_refs[consumed:])
                    record_spool = self._spool
                    payload_builder = getattr(self._stateful_policy, "build_payload", None)
                    payload = (
                        payload_builder(record_spool.iter_units(refs), boundary)
                        if callable(payload_builder) else boundary.payload
                    )
                    task_spool = record_spool.new_sibling()
                    record_spool.copy_units(refs, task_spool)
                    tasks.append(RecordTask(
                        record_id=boundary.record_id,
                        unit_ids=tuple(item[0] for item in refs),
                        payload=payload,
                        next_unit_index=refs[-1][1] + 1,
                        source_spool_directory=str(task_spool.directory),
                    ))
                    self._pending_refs = list(remaining_refs)
                    self._committed_spool_refs.extend(refs)
                    self._emit(
                        "record_boundary_emitted",
                        record_id=boundary.record_id,
                        unit_ids=[item[0] for item in refs],
                        consumed_unit_count=consumed,
                        retained_lookahead_count=len(remaining_refs),
                    )
                else:
                    tasks.extend(self._tasks_from_boundaries(boundaries))
            else:
                # A domain adapter may identify the first unit belonging to
                # its active record. Drop preceding preamble instead of
                # accidentally attaching it to the first logical record.
                active_start = getattr(
                    self._stateful_policy, "pending_record_start_unit_id", None
                )
                if active_start is not None:
                    if self._spool is not None:
                        start_position = next(
                            (index for index, ref in enumerate(self._pending_refs)
                             if ref[0] == active_start),
                            None,
                        )
                        if start_position is not None and start_position:
                            discarded = tuple(self._pending_refs[:start_position])
                            self._spool.discard_units(discarded)
                            self._pending_refs = self._pending_refs[start_position:]
                    else:
                        start_position = next(
                            (index for index, item in enumerate(self._pending_units)
                             if item.unit_id == active_start),
                            None,
                        )
                        if start_position is not None and start_position:
                            del self._pending_units[:start_position]
                self._emit(
                    "record_boundary_not_yet_confirmed",
                    pending_unit_count=(len(self._pending_refs) if self._spool is not None else len(self._pending_units)),
                    decision="retained_pending_context",
                )
        else:
            while self._pending_units:
                boundaries = tuple(self._boundary_detector(tuple(self._pending_units)))
                if not boundaries:
                    self._emit(
                        "record_boundary_not_yet_confirmed",
                        pending_unit_count=len(self._pending_units),
                        pending_unit_ids=list(self.pending_unit_ids),
                        pending_pages=[item.location.get("page") for item in self._pending_units],
                        decision="retained_pending_context",
                    )
                    break
                tasks.extend(self._tasks_from_boundaries((boundaries[0],)))
        return tuple(tasks)

    def flush(self) -> tuple[RecordTask, ...]:
        """Finalize the trailing record at a confirmed end-of-document boundary.

        Without an explicit finalizer, pending units remain untouched. This
        prevents generic extraction from silently treating arbitrary trailing
        content as a complete logical record.
        """
        if not self._pending_units and not self._pending_refs:
            return ()
        if self._finalizer is None and self._stateful_policy is None:
            self._emit(
                "record_finalizer_deferred",
                pending_unit_count=len(self._pending_units),
                pending_unit_ids=[item.unit_id for item in self._pending_units],
                reason="no finalizer configured; trailing context remains pending",
            )
            return ()
        boundary = (
            self._stateful_policy.finish()
            if self._stateful_policy is not None
            else self._finalizer(tuple(self._pending_units))
        )
        if boundary is None:
            self._emit(
                "record_finalizer_deferred",
                pending_unit_count=len(self._pending_units),
                pending_unit_ids=[item.unit_id for item in self._pending_units],
                reason="configured finalizer did not confirm a complete trailing record",
            )
            return ()
        if self._spool is not None and self._stateful_policy is not None:
            if boundary.consumed_unit_count != len(self._pending_refs):
                raise ValueError("A spooled finalizer must consume the complete active record.")
            refs = tuple(self._pending_refs)
            payload_builder = getattr(self._stateful_policy, "build_payload", None)
            payload = (
                payload_builder(self._spool.iter_units(refs), boundary)
                if callable(payload_builder) else boundary.payload
            )
            task_spool = self._spool.new_sibling()
            self._spool.copy_units(refs, task_spool)
            self._pending_refs.clear()
            self._committed_spool_refs.extend(refs)
            task = RecordTask(
                record_id=boundary.record_id,
                unit_ids=tuple(item[0] for item in refs),
                payload=payload,
                next_unit_index=refs[-1][1] + 1,
                source_spool_directory=str(task_spool.directory),
            )
            return (task,)
        if boundary.consumed_unit_count != len(self._pending_units):
            raise ValueError("A finalizer must consume all pending source units.")
        return self._tasks_from_boundaries((boundary,))

    def checkpoint_saved(self) -> None:
        """Prune consumed units only after the replacement state is durable."""
        if self._spool is not None and self._committed_spool_refs:
            self._spool.discard_units(tuple(self._committed_spool_refs))
            self._committed_spool_refs.clear()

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
            "spooled_unit_refs": [
                {"unit_id": unit_id, "index": index}
                for unit_id, index in self._pending_refs
            ],
            "spool_directory": str(self._spool.directory) if self._spool is not None else None,
            "next_unit_index": self._next_unit_index,
            "last_unit_id": self._last_unit_id,
            "boundary_policy_state": (
                self._stateful_policy.snapshot()
                if self._stateful_policy is not None else None
            ),
        }

    @classmethod
    def from_pending_state(
        cls,
        boundary_detector: BoundaryDetector,
        state: dict[str, Any] | None,
        *,
        finalizer: BoundaryFinalizer | None = None,
        event_callback: Callable[[dict[str, Any]], Any] | None = None,
        spool: RecordUnitSpool | None = None,
    ) -> IncrementalRecordAssembler:
        """Restore unfinished units after validating their serialized shape."""
        if not state:
            return cls(boundary_detector, finalizer=finalizer, event_callback=event_callback, spool=spool)
        raw_units = state.get("units", [])
        if not isinstance(raw_units, list):
            raise TypeError("Pending assembler state must contain a units list.")
        units: list[SourceUnit] = []
        for item in raw_units:
            if not isinstance(item, dict) or not isinstance(item.get("extraction"), dict):
                raise TypeError("Pending source unit is malformed.")
            units.append(SourceUnit(
                unit_id=str(item["unit_id"]),
                index=int(item["index"]),
                source_kind=str(item["source_kind"]),
                location=dict(item.get("location") or {}),
                extraction=extraction_from_dict(item["extraction"]),
            ))
        next_index = int(state.get("next_unit_index", 0))
        if units and next_index <= units[-1].index:
            raise ValueError("Pending assembler next_unit_index is inconsistent.")
        assembler = cls(
            boundary_detector,
            finalizer=finalizer,
            pending_units=tuple(units),
            next_unit_index=next_index,
            event_callback=event_callback,
            spool=spool,
        )
        assembler._last_unit_id = state.get("last_unit_id")
        raw_refs = state.get("spooled_unit_refs", [])
        if raw_refs:
            if assembler._spool is None:
                raise ValueError("Checkpoint contains spooled units but no spool was configured.")
            assembler._pending_refs = [
                (str(item["unit_id"]), int(item["index"])) for item in raw_refs
            ]
        policy_state = state.get("boundary_policy_state")
        if assembler._stateful_policy is not None and policy_state is not None:
            if not isinstance(policy_state, dict):
                raise TypeError("Boundary policy checkpoint state must be an object.")
            assembler._stateful_policy.restore(policy_state)
        return assembler
