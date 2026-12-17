"""PDF text and embedded-image extraction using optional PyMuPDF."""

import base64
from pathlib import Path

from docintel.errors import ExtractionError
from docintel.models import ExtractionResult, ExtractedText, metadata_for


class PdfExtractor:
    name = "pymupdf"
    extensions = (".pdf",)

    def extract(self, source_path: str) -> ExtractionResult:
        try:
            import fitz
        except ImportError as exc:
            raise ExtractionError(
                "PDF support requires PyMuPDF. Install with: pip install "
                "python-document-intelligence[pdf]"
            ) from exc

        path = Path(source_path)
        try:
            metadata = metadata_for(path)
            text_segments: list[ExtractedText] = []
            images: list[dict[str, object]] = []
            with fitz.open(path) as document:
                for page_index, page in enumerate(document, start=1):
                    page_text = page.get_text("text")
                    if page_text.strip():
                        text_segments.append(
                            ExtractedText(text=page_text, page_number=page_index)
                        )
                    for image_index, image_info in enumerate(page.get_images(full=True), start=1):
                        xref = int(image_info[0])
                        extracted = document.extract_image(xref)
                        image_bytes = extracted["image"]
                        extension = str(extracted.get("ext", "bin"))
                        images.append(
                            {
                                "filename": f"{path.stem}_page_{page_index}_image_{image_index}.{extension}",
                                "media_type": f"image/{extension}",
                                "data_base64": base64.b64encode(image_bytes).decode("ascii"),
                                "page_number": page_index,
                                "xref": xref,
                                "width": int(extracted.get("width", 0)),
                                "height": int(extracted.get("height", 0)),
                            }
                        )
        except Exception as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise ExtractionError(f"Could not extract PDF '{source_path}': {exc}") from exc

        warnings = ()
        if not text_segments:
            warnings = ("No selectable text found; the PDF may require OCR.",)
        return ExtractionResult(
            metadata=metadata,
            content_type="pdf",
            text=tuple(text_segments),
            images=tuple(images),
            warnings=warnings,
            engine=self.name,
        )
