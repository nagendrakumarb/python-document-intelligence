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
