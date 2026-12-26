"""Disk-backed storage for source units belonging to an unfinished record.

The spool keeps large extracted payloads (including original image bytes) out
of the assembler's resident working set. It is deliberately record- and
document-domain neutral; boundary policy remains a separate concern.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from docintel.checkpoint import extraction_from_dict
from docintel.source_units import SourceUnit


class RecordUnitSpool:
    """Persist source units as independently recoverable JSON files.

    One file is written atomically per source unit. The spool object retains no
    source payloads in memory; iteration decodes one unit at a time. Use one
    directory per active logical record and persist that directory in the
    record checkpoint so a process restart can reopen it.
    """

    _PATTERN = "unit-*.json"

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory).expanduser().resolve()
        self.directory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _serialize(unit: SourceUnit) -> str:
        if unit.index < 0:
            raise ValueError("A spooled source unit must have a non-negative index.")
        payload = {
            "unit_id": unit.unit_id,
            "index": unit.index,
            "source_kind": unit.source_kind,
            "location": unit.location,
            "extraction": unit.extraction.to_dict(),
        }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _filename(unit: SourceUnit) -> str:
        identity = hashlib.sha256(unit.unit_id.encode("utf-8")).hexdigest()[:16]
        return f"unit-{unit.index:020d}-{identity}.json"

    def new_sibling(self) -> RecordUnitSpool:
        """Create a fresh, isolated spool beside this one.

        Index-derived names can collide after checkpoint resume, allowing a
        committed record cleanup to remove its successor's pending units.
        """
        directory = Path(tempfile.mkdtemp(prefix="active-", dir=self.directory.parent))
        return RecordUnitSpool(directory)

    def append(self, unit: SourceUnit) -> Path:
        """Durably append a unit; identical retries are idempotent."""
        content = self._serialize(unit)
        target = self.directory / self._filename(unit)
        if target.exists():
            if target.read_text(encoding="utf-8") != content:
                raise ValueError(
                    f"Spool unit '{unit.unit_id}' already exists with different content."
                )
            return target

        temporary = target.with_name(target.name + ".tmp")
        try:
            temporary.write_text(content, encoding="utf-8")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def __len__(self) -> int:
        return sum(1 for _ in self.directory.glob(self._PATTERN))

    def iter_units(
        self, unit_refs: tuple[tuple[str, int], ...] | None = None
    ) -> Iterator[SourceUnit]:
        """Read selected units in source order, materializing one at a time."""
        if unit_refs is None:
            paths = sorted(self.directory.glob(self._PATTERN))
        else:
            paths = []
            for unit_id, index in unit_refs:
                identity = hashlib.sha256(unit_id.encode("utf-8")).hexdigest()[:16]
                paths.append(self.directory / f"unit-{index:020d}-{identity}.json")
        for path in paths:
            payload: Any = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or not isinstance(
                payload.get("extraction"), dict
            ):
                raise TypeError(f"Malformed source unit spool entry: {path.name}")
            yield SourceUnit(
                unit_id=str(payload["unit_id"]),
                index=int(payload["index"]),
                source_kind=str(payload["source_kind"]),
                location=dict(payload.get("location") or {}),
                extraction=extraction_from_dict(payload["extraction"]),
            )

    def copy_units(
        self, unit_refs: tuple[tuple[str, int], ...], destination: RecordUnitSpool
    ) -> None:
        """Copy units into an independently owned record spool."""
        destination.directory.mkdir(parents=True, exist_ok=True)
        for unit_id, index in unit_refs:
            identity = hashlib.sha256(unit_id.encode("utf-8")).hexdigest()[:16]
            source = self.directory / f"unit-{index:020d}-{identity}.json"
            target = destination.directory / source.name
            if not source.is_file():
                raise FileNotFoundError(f"Missing spooled source unit: {unit_id}")
            if target.exists():
                if target.read_bytes() != source.read_bytes():
                    raise ValueError(f"Conflicting spooled source unit: {unit_id}")
            else:
                temporary = target.with_name(target.name + ".tmp")
                try:
                    temporary.write_bytes(source.read_bytes())
                    os.replace(temporary, target)
                finally:
                    temporary.unlink(missing_ok=True)

    def discard_units(self, unit_refs: tuple[tuple[str, int], ...]) -> None:
        """Discard selected source units, for example preamble before a record."""
        for unit_id, index in unit_refs:
            identity = hashlib.sha256(unit_id.encode("utf-8")).hexdigest()[:16]
            path = self.directory / f"unit-{index:020d}-{identity}.json"
            path.unlink(missing_ok=True)

    def clear(self) -> None:
        """Remove persisted units after the owning record is committed."""
        for path in self.directory.glob(self._PATTERN):
            path.unlink()
        for path in self.directory.glob("unit-*.json.tmp"):
            path.unlink(missing_ok=True)
