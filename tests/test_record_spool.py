from __future__ import annotations

import pytest

from docintel.models import DocumentMetadata, ExtractionResult
from docintel.record_spool import RecordUnitSpool
from docintel.source_units import SourceUnit


def _unit(unit_id: str, index: int, *, image_data: str | None = None) -> SourceUnit:
    images = ()
    if image_data is not None:
        images = ({"id": "image-1", "data_base64": image_data},)
    return SourceUnit(
        unit_id=unit_id,
        index=index,
        source_kind="fixture",
        location={"page_number": index + 1, "region": "body"},
        extraction=ExtractionResult(
            metadata=DocumentMetadata(
                source_path="fixture.pdf",
                filename="fixture.pdf",
                extension=".pdf",
                size_bytes=1,
            ),
            content_type="pdf",
            images=images,
        ),
    )


def test_spool_round_trips_units_in_source_order_without_holding_them(tmp_path):
    spool = RecordUnitSpool(tmp_path / "active-record")
    first = _unit("page-1", 0)
    second = _unit("page-2", 1, image_data="cHJlc2VydmVkLW9yaWdpbmFsLWltYWdl")

    spool.append(second)
    spool.append(first)

    assert len(spool) == 2
    restored = list(RecordUnitSpool(tmp_path / "active-record").iter_units())
    assert [unit.unit_id for unit in restored] == ["page-1", "page-2"]
    assert restored[1].extraction.images[0]["data_base64"] == (
        "cHJlc2VydmVkLW9yaWdpbmFsLWltYWdl"
    )
    assert restored[1].location == {"page_number": 2, "region": "body"}


def test_spool_append_is_idempotent_but_rejects_changed_replay(tmp_path):
    spool = RecordUnitSpool(tmp_path / "active-record")
    unit = _unit("page-1", 0)

    first_path = spool.append(unit)
    assert spool.append(unit) == first_path
    assert len(spool) == 1

    with pytest.raises(ValueError, match="different content"):
        spool.append(_unit("page-1", 0, image_data="different"))


def test_spool_clear_removes_persisted_units(tmp_path):
    spool = RecordUnitSpool(tmp_path / "active-record")
    spool.append(_unit("page-1", 0))

    spool.clear()

    assert len(spool) == 0
    assert list(spool.iter_units()) == []
