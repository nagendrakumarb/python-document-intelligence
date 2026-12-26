from hashlib import sha256
from pathlib import Path

from docintel.record_spool import RecordUnitSpool


def test_successor_spool_is_isolated_from_committed_record_cleanup(tmp_path: Path) -> None:
    record_spool = RecordUnitSpool(tmp_path / "active-20")
    successor_spool = record_spool.new_sibling()

    assert successor_spool.directory != record_spool.directory
    assert successor_spool.directory.parent == record_spool.directory.parent

    record_file = record_spool.directory / "unit-record.json"
    successor_file = successor_spool.directory / "unit-successor.json"
    record_file.write_text("record", encoding="utf-8")
    successor_file.write_text("successor", encoding="utf-8")

    record_spool.clear()

    assert not record_file.exists()
    assert successor_file.read_text(encoding="utf-8") == "successor"


def test_record_spool_copy_isolated_from_active_checkpoint_cleanup(tmp_path: Path) -> None:
    active = RecordUnitSpool(tmp_path / "active")
    record = active.new_sibling()
    unit_id = "pdf:block:19"
    index = 19
    identity = sha256(unit_id.encode("utf-8")).hexdigest()[:16]
    filename = f"unit-{index:020d}-{identity}.json"
    active_file = active.directory / filename
    active_file.write_text('{"unit_id":"pdf:block:19"}', encoding="utf-8")

    active.copy_units(((unit_id, index),), record)
    record_file = record.directory / filename

    assert active_file.read_text(encoding="utf-8") == record_file.read_text(encoding="utf-8")

    record.clear()
    assert active_file.exists()

    active.discard_units(((unit_id, index),))
    assert not active_file.exists()
