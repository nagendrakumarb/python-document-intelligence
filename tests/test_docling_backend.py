from pathlib import Path
from types import SimpleNamespace

from docintel.docling_backend import DoclingBackend, DoclingOptions


class FakeConverter:
    def __init__(self, document):
        self.document = document

    def convert(self, _path, progress_callback=None):
        if progress_callback is not None:
            progress_callback(type("PageCompletedProgress", (), {
                "completed_pages": 1, "total_pages": 3, "page_no": 1, "success": True
            })())
        return SimpleNamespace(document=self.document, errors=[])


class FakePictureImage:
    def save(self, destination, format):
        assert format == "PNG"
        destination.write(b"fake-png-payload")


class FakeDocument:
    def __init__(self):
        self.text_item = SimpleNamespace(
            label=SimpleNamespace(value="text"),
            text="A heading",
            self_ref="#/texts/0",
            parent=SimpleNamespace(cref="#/groups/0"),
            children=[SimpleNamespace(cref="#/texts/1")],
            prov=[SimpleNamespace(
                page_no=1,
                bbox=SimpleNamespace(l=10, t=20, r=100, b=40, coord_origin=SimpleNamespace(value="BOTTOMLEFT")),
            )],
        )
        self.table_item = SimpleNamespace(
            label=SimpleNamespace(value="table"),
            self_ref="#/tables/0",
            parent=None,
            captions=[SimpleNamespace(cref="#/texts/2")],
            references=[SimpleNamespace(cref="#/texts/3")],
            footnotes=[SimpleNamespace(cref="#/texts/4")],
            prov=[],
            export_to_markdown=lambda _doc: "| A | B |",
            data=SimpleNamespace(table_cells=[
                SimpleNamespace(
                    text="A", row_span=1, col_span=1,
                    start_row_offset_idx=0, end_row_offset_idx=1,
                    start_col_offset_idx=0, end_col_offset_idx=1,
                    column_header=True, row_header=False, row_section=False,
                    bbox=None,
                ),
                SimpleNamespace(
                    text="B", row_span=1, col_span=1,
                    start_row_offset_idx=0, end_row_offset_idx=1,
                    start_col_offset_idx=1, end_col_offset_idx=2,
                    column_header=True, row_header=False, row_section=False,
                    bbox=None,
                ),
            ]),
        )
        self.picture_item = SimpleNamespace(
            label=SimpleNamespace(value="picture"),
            self_ref="#/pictures/0",
            prov=[],
            get_image=lambda _doc: FakePictureImage(),
        )

    def export_to_dict(self):
        return {"schema_name": "DoclingDocument", "body": {"children": []}}

    def iterate_items(self, **_kwargs):
        yield self.text_item, 0
        yield self.table_item, 1
        yield self.picture_item, 1


def test_docling_adapter_preserves_native_document_and_provenance(tmp_path: Path):
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"sample")
    document = FakeDocument()
    backend = DoclingBackend(converter=FakeConverter(document))

    result = backend.extract(source)

    assert result.engine == "docling"
    assert result.native_document["schema_name"] == "DoclingDocument"
    assert result.text[0].text == "A heading"
    assert result.blocks[0].source.page_number == 1
    assert result.blocks[0].source.bounding_box == (10.0, 20.0, 100.0, 40.0)
    assert result.blocks[0].source.coordinate_origin == "BOTTOMLEFT"
    assert result.blocks[1].kind == "table"
    assert result.tables[0]["markdown"] == "| A | B |"
    assert [cell["text"] for cell in result.tables[0]["cells"]] == ["A", "B"]
    assert result.tables[0]["cells"][0]["start_column"] == 0
    assert result.tables[0]["cells"][1]["start_column"] == 1
    assert result.tables[0]["cells"][0]["is_column_header"] is True
    assert result.blocks[1].attributes["table_structure"]["cells"] == result.tables[0]["cells"]
    assert result.blocks[1].attributes["table_structure"]["markdown"] == "| A | B |"
    assert result.images[0]["id"] == "#/pictures/0"
    assert result.images[0]["mime_type"] == "image/png"
    assert result.images[0]["data_base64"] == "ZmFrZS1wbmctcGF5bG9hZA=="
    assert result.blocks[2].asset_id == "#/pictures/0"
    assert result.blocks[0].parent_block_id == "#/groups/0"
    assert result.blocks[0].child_block_ids == ("#/texts/1",)
    assert result.blocks[1].caption_block_ids == ("#/texts/2",)
    assert result.blocks[1].reference_block_ids == ("#/texts/3",)
    assert result.blocks[1].footnote_block_ids == ("#/texts/4",)
    assert result.blocks[1].related_block_ids == ("#/texts/2", "#/texts/3", "#/texts/4")


def test_docling_options_are_domain_neutral():
    options = DoclingOptions(ocr_engine="easyocr", languages=("en", "fr"))
    assert options.ocr_engine == "easyocr"
    assert options.languages == ("en", "fr")



def test_docling_backend_forwards_page_progress(tmp_path: Path):
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"sample")
    events = []
    backend = DoclingBackend(converter=FakeConverter(FakeDocument()))

    backend.extract(source, progress_callback=events.append)

    assert events[0]["stage"] == "ocr_configuration"
    assert "unspecified; Docling defaults apply" in events[0]["detail"]
    assert "does not expose per-page OCR invocation" in events[0]["detail"]
    assert events[1] == {
        "stage": "document_pages",
        "completed": 1,
        "total": 3,
        "detail": "Page 1 completed",
    }
