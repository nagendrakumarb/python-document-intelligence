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

    def save_pending_record(self, pending_record: dict[str, Any] | None) -> None:
        """Save partial assembly without marking it as a completed record."""
        self._state["pending_record"] = pending_record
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
    ) -> None:
        """Atomically save one finished record and the units it completes.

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

        completed = set(self._state["completed_units"])
        completed.update(record["unit_ids"])
        self._state["completed_units"] = sorted(completed)
        self._state["next_unit_index"] = max(
            self._state["next_unit_index"], next_unit_index
        )
        self._state["pending_record"] = None
        self._save()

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
