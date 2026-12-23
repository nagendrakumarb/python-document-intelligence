"""Atomic per-record checkpoints for incremental document processing.

The existing extraction checkpoint stores a completed whole-document extraction.
This store is the durable ledger for the new unit -> record -> save workflow.
It is deliberately format- and domain-neutral.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from docintel.checkpoint import source_fingerprint

RECORD_CHECKPOINT_VERSION = 1


class RecordCheckpointStore:
    """Persist completed records and resumable in-progress assembly state."""

    def __init__(self, checkpoint_path: str | Path, source_path: str | Path) -> None:
        self.path = Path(checkpoint_path).expanduser().resolve()
        self.source_path = Path(source_path).expanduser().resolve()
        self._fingerprint = source_fingerprint(self.source_path)
        self._state = self._load() or self._empty_state()

    def _empty_state(self) -> dict[str, Any]:
        return {
            "checkpoint_version": RECORD_CHECKPOINT_VERSION,
            "source": self._fingerprint,
            "completed_units": [],
            "records": [],
            "pending_tasks": [],
            "pending_record": None,
            "next_unit_index": 0,
        }

    def _load(self) -> dict[str, Any] | None:
        if not self.path.is_file():
            return None
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        if not isinstance(state, dict):
            return None
        if state.get("checkpoint_version") != RECORD_CHECKPOINT_VERSION:
            return None
        if state.get("source") != self._fingerprint:
            return None
        if not isinstance(state.get("completed_units"), list):
            return None
        if not isinstance(state.get("records"), list):
            return None
        if not isinstance(state.get("pending_tasks", []), list):
            return None
        if not isinstance(state.get("next_unit_index"), int):
            return None
        return state

    @property
    def completed_units(self) -> frozenset[str]:
        return frozenset(self._state["completed_units"])

    @property
    def records(self) -> tuple[dict[str, Any], ...]:
        return tuple(self._state["records"])

    @property
    def pending_record(self) -> dict[str, Any] | None:
        pending = self._state["pending_record"]
        return dict(pending) if isinstance(pending, dict) else None

    @property
    def next_unit_index(self) -> int:
        return self._state["next_unit_index"]

    @property
    def pending_tasks(self) -> tuple[dict[str, Any], ...]:
        """Tasks discovered by the producer but not yet committed by a handler."""
        return tuple(dict(item) for item in self._state.get("pending_tasks", []))

    def enqueue_task(self, task: dict[str, Any]) -> bool:
        """Durably queue a task before it enters the in-memory queue.

        Returns False when the same task is already waiting or completed.
        """
        record_id = task.get("record_id")
        if not isinstance(record_id, str) or not record_id:
            raise ValueError("A queued task requires a non-empty record_id.")
        if any(item.get("record_id") == record_id for item in self._state["records"]):
            return False
        existing = next(
            (item for item in self._state.get("pending_tasks", [])
             if item.get("record_id") == record_id),
            None,
        )
        if existing is not None:
            if existing != task:
                raise ValueError(f"Queued record '{record_id}' cannot be changed in place.")
            return False
        self._state.setdefault("pending_tasks", []).append(task)
        self._save()
        return True

    def save_pending_record(
        self,
        pending_record: dict[str, Any] | None,
        *,
        completed_unit_id: str | None = None,
        next_unit_index: int | None = None,
    ) -> None:
        """Atomically save partial assembly and advance a fully consumed unit."""
        self._state["pending_record"] = pending_record
        if completed_unit_id is not None:
            completed = set(self._state["completed_units"])
            completed.add(completed_unit_id)
            self._state["completed_units"] = sorted(completed)
        if next_unit_index is not None:
            self._state["next_unit_index"] = max(
                self._state["next_unit_index"], next_unit_index
            )
        self._save()

    def mark_unit_completed(self, unit_id: str, next_unit_index: int) -> None:
        """Mark a source unit consumed after its effects have been checkpointed."""
        if unit_id not in self._state["completed_units"]:
            self._state["completed_units"].append(unit_id)
        self._state["next_unit_index"] = max(
            self._state["next_unit_index"], next_unit_index
        )
        self._save()

    def commit_record(
        self,
        record_id: str,
        unit_ids: list[str] | tuple[str, ...],
        payload: dict[str, Any],
        next_unit_index: int,
        source_spool_directory: str | None = None,
    ) -> None:
        """Atomically save one finished record and remove its queued task.

        Source units are marked complete separately, after the producer has
        durably saved all tasks and unfinished assembly from that source unit.
        Replaying the same commit is idempotent. Reusing an ID for different
        content is rejected rather than silently overwriting completed work.
        """
        record = {
            "record_id": record_id,
            "unit_ids": list(dict.fromkeys(unit_ids)),
            "payload": payload,
        }
        existing = next(
            (item for item in self._state["records"]
             if item.get("record_id") == record_id),
            None,
        )
        if existing is not None:
            if existing != record:
                raise ValueError(
                    f"Completed record '{record_id}' cannot be changed in place."
                )
        else:
            self._state["records"].append(record)

        self._state["pending_tasks"] = [
            item for item in self._state.get("pending_tasks", [])
            if item.get("record_id") != record_id
        ]
        self._save()
        if source_spool_directory is not None:
            from docintel.record_spool import RecordUnitSpool

            RecordUnitSpool(source_spool_directory).clear()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(
                json.dumps(self._state, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)
