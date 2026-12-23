"""Atomic per-record checkpoints for incremental document processing.

The manifest stores compact processing state and record identities. Completed
record payloads live in independent files so committing one record never
rewrites or reloads every previous record.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from docintel.checkpoint import source_fingerprint

RECORD_CHECKPOINT_VERSION = 2


class RecordCheckpointStore:
    """Persist completed records separately from resumable pipeline state."""

    def __init__(self, checkpoint_path: str | Path, source_path: str | Path) -> None:
        self.path = Path(checkpoint_path).expanduser().resolve()
        self.source_path = Path(source_path).expanduser().resolve()
        self._records_directory = self.path.with_name(self.path.name + ".records")
        self._fingerprint = source_fingerprint(self.source_path)
        loaded = self._load()
        if loaded is not None and loaded.get("checkpoint_version") == 1:
            self._state = self._migrate_v1_state(loaded)
            self._save()
        else:
            self._state = loaded or self._empty_state()
            if loaded is not None:
                normalized = self._normalize_state(self._state)
                if normalized != self._state:
                    self._state = normalized
                    self._save()

    @staticmethod
    def _normalize_state(state: dict[str, Any]) -> dict[str, Any]:
        """Repair duplicate manifest references without duplicating record payloads."""
        normalized = dict(state)
        normalized["completed_units"] = list(dict.fromkeys(state["completed_units"]))
        normalized["records"] = list(dict.fromkeys(state["records"]))
        completed_ids = set(normalized["records"])
        pending_by_id: dict[str, dict[str, Any]] = {}
        for task in state.get("pending_tasks", []):
            if not isinstance(task, dict) or not isinstance(task.get("record_id"), str):
                raise ValueError("Checkpoint contains a malformed pending record task.")
            record_id = task["record_id"]
            if record_id in completed_ids:
                continue
            previous = pending_by_id.get(record_id)
            if previous is not None and previous != task:
                raise ValueError(
                    f"Checkpoint contains conflicting pending tasks for record '{record_id}'."
                )
            pending_by_id.setdefault(record_id, task)
        normalized["pending_tasks"] = list(pending_by_id.values())
        return normalized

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
        if state.get("checkpoint_version") not in (1, RECORD_CHECKPOINT_VERSION):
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
        if state.get("checkpoint_version") == RECORD_CHECKPOINT_VERSION and any(
            not isinstance(record_id, str) for record_id in state["records"]
        ):
            return None
        if state.get("checkpoint_version") == 1 and any(
            not isinstance(record, dict) or not isinstance(record.get("record_id"), str)
            for record in state["records"]
        ):
            return None
        return state

    def _migrate_v1_state(self, state: dict[str, Any]) -> dict[str, Any]:
        """Move legacy embedded record payloads into independently stored files."""
        record_ids: list[str] = []
        for record in state["records"]:
            self._write_record_file(record)
            record_ids.append(record["record_id"])
        migrated = dict(state)
        migrated["checkpoint_version"] = RECORD_CHECKPOINT_VERSION
        migrated["records"] = list(dict.fromkeys(record_ids))
        migrated.setdefault("pending_tasks", [])
        migrated.setdefault("pending_record", None)
        return migrated

    def _record_path(self, record_id: str) -> Path:
        identity = hashlib.sha256(record_id.encode("utf-8")).hexdigest()
        return self._records_directory / f"{identity}.json"

    def _write_record_file(self, record: dict[str, Any]) -> None:
        record_id = record.get("record_id")
        if not isinstance(record_id, str) or not record_id:
            raise ValueError("A completed record requires a non-empty record_id.")
        self._records_directory.mkdir(parents=True, exist_ok=True)
        target = self._record_path(record_id)
        content = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        if target.exists():
            if target.read_text(encoding="utf-8") != content:
                raise ValueError(
                    f"Completed record '{record_id}' cannot be changed in place."
                )
            return
        temporary = target.with_name(target.name + ".tmp")
        try:
            temporary.write_text(content, encoding="utf-8")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def _read_record(self, record_id: str) -> dict[str, Any]:
        payload = json.loads(self._record_path(record_id).read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("record_id") != record_id:
            raise ValueError(f"Malformed completed record checkpoint: {record_id}")
        return payload

    @property
    def completed_units(self) -> frozenset[str]:
        return frozenset(self._state["completed_units"])

    @property
    def records(self) -> tuple[dict[str, Any], ...]:
        """Compatibility accessor; prefer iter_records for bounded-memory reads."""
        return tuple(self.iter_records())

    def iter_records(self) -> Iterator[dict[str, Any]]:
        """Yield completed record payloads one at a time from disk."""
        for record_id in self._state["records"]:
            yield self._read_record(record_id)

    @property
    def completed_record_count(self) -> int:
        """Return the manifest count without loading completed record payloads."""
        return len(self._state["records"])

    @property
    def next_unit_index(self) -> int:
        return self._state["next_unit_index"]

    @property
    def pending_record(self) -> dict[str, Any] | None:
        pending = self._state["pending_record"]
        return dict(pending) if isinstance(pending, dict) else None

    @property
    def pending_tasks(self) -> tuple[dict[str, Any], ...]:
        """Tasks discovered by the producer but not yet committed by a handler."""
        return tuple(dict(item) for item in self._state.get("pending_tasks", []))

    def enqueue_task(self, task: dict[str, Any]) -> bool:
        """Durably queue a task before it enters the in-memory queue."""
        record_id = task.get("record_id")
        if not isinstance(record_id, str) or not record_id:
            raise ValueError("A queued task requires a non-empty record_id.")
        if record_id in self._state["records"]:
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
        """Persist one record atomically, then remove its durable queue entry.

        The record file is written before the manifest. A crash between those
        writes leaves a recoverable orphan that an idempotent retry can adopt.
        """
        record = {
            "record_id": record_id,
            "unit_ids": list(dict.fromkeys(unit_ids)),
            "payload": payload,
        }
        self._write_record_file(record)
        if record_id not in self._state["records"]:
            self._state["records"].append(record_id)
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
