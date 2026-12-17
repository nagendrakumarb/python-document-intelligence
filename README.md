# Python Document Intelligence

A modular Python platform for extracting, preserving, understanding, and structuring information from documents.

## One core, multiple access surfaces

- **Python library** — reusable functionality for Python applications.
- **CLI** — independent terminal interface.
- **REST API** — optional independent HTTP interface.
- **CSnakes** — direct in-process Python integration for the local .NET Creator.

The Creator calls the Python core through CSnakes. It does not require an HTTP server. Every adapter delegates to the same core.

## Preserve context before interpreting

A puzzle, chart, labelled diagram, or illustrated instruction may depend on relationships between words, shapes, positions, and visual elements. OCR text observations therefore remain attached to their original image or visual content block.

## Implemented extraction and processing

- UTF-8 text and Markdown-like file extraction into source-traceable blocks.
- PDF page text and embedded images using PyMuPDF, with page and image placement metadata.
- Excel workbook and worksheet extraction using openpyxl, with rows and source ranges.
- Image metadata and original bytes using Pillow.
- Shared extraction contracts, CLI, optional REST API, and CSnakes-compatible entrypoints.
- Context-preserving content blocks and conservative processing plans.
- Pluggable OCR engine contract and an EasyOCR adapter.
- OCR observations retain engine identity, confidence, and image-pixel bounding boxes and can be attached to their source visual block.
- Optional OpenCV preprocessing: explicit rotation, automatic deskew, median denoising, CLAHE contrast enhancement, maximum-dimension resizing, and adaptive thresholding.
- Affine coordinate transformation metadata maps processed-image OCR boxes back to original image pixels.

The contextual routing policy is deterministic, not an AI vision system. OCR recognizes text; it does not independently interpret diagrams or solve puzzles. PDF page text is currently grouped by page rather than reconstructed into exact visual reading order.

## OCR and image preprocessing

Install only the optional capabilities you need:

```bash
python -m pip install -e ".[ocr]"
python -m pip install -e ".[opencv]"
```

Example preprocessing:

```python
from docintel.image_preprocessing import ImagePreprocessor, PreprocessingOptions

prepared = ImagePreprocessor().process(
    "scan.png",
    PreprocessingOptions(
        auto_deskew=True,
        denoise=True,
        enhance_contrast=True,
        max_dimension=2400,
        threshold=False,
    ),
)
print(prepared.original_size, prepared.processed_size)
print(prepared.coordinate_transform.map_bounding_box((20, 30, 180, 70)))
```

The preprocessor never overwrites the source image. Its returned image is in memory; the affine transform records rotation, deskew, and resizing so OCR coordinates can be mapped back to the original image. Contrast, denoising, and thresholding do not change pixel geometry.

EasyOCR is lazily loaded and remains optional. PaddleOCR and Tesseract are not integrated yet; the common OCR engine contract allows them to be added and benchmarked later.

## Install and test

Requires Python 3.11+.

```bash
python -m pip install -e ".[dev,pdf,excel,images]"
pytest
ruff check src tests
```

Install optional interfaces with `python -m pip install -e ".[api,dev]"`. OCR and OpenCV are installed separately with their extras above.

## Design principles

- Preserve original files and assets.
- Preserve source order, coordinates, and relationships.
- Keep heavy engines optional and lazily loaded.
- Never silently invent extracted content or associations.
- Send uncertain results for human review.
- Support local execution; no cloud hosting is required.
- Accuracy claims must be supported by benchmark results.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md).

## License

No license has been selected yet. Until a license is added, reuse permissions are not granted by this repository.
