# Python Document Intelligence

A modular Python platform for extracting, preserving, understanding, and structuring information from documents.

## One core, multiple access surfaces

- **Python library** — reusable functionality for Python applications.
- **CLI** — independent terminal interface.
- **REST API** — optional independent HTTP interface.
- **CSnakes** — direct in-process Python integration for the .NET Creator application.

**Important:** .NET Creator calls the Python core through CSnakes. It does not call this product's REST API or require an HTTP server. Every adapter delegates to the same core; processing logic is not duplicated.

## Core design principle: preserve context before interpreting

A puzzle, chart, labelled diagram, or illustrated instruction may depend on the relationship between text and visual elements. The system must not split text from images merely because OCR can recognize words.

The architecture therefore introduces:
- Ordered, source-traceable content blocks.
- OCR text observations that can remain attached to the image where they were found.
- Processing plans that distinguish native text, OCR, visual understanding, multimodal understanding, table analysis, and human review.
- Conservative handling of uncertain content.

The current routing policy is a deterministic foundation, not yet an AI vision system. Visual and multimodal model integration and extractor-to-block normalization are upcoming milestones.

## Implemented extraction

- UTF-8 text and Markdown-like file extraction.
- PDF page text extraction and embedded-image extraction using PyMuPDF.
- Excel workbook and worksheet extraction using openpyxl.
- Image metadata extraction and preservation of original image bytes using Pillow.
- Shared extraction result format with source path, page/sheet/region traceability.
- CLI, optional REST API, and CSnakes-compatible Python entrypoints.
- Context-preserving content-block, OCR-observation, processing-decision, and analysis-plan contracts.
- Initial context-aware manager and tests.

PDFs without selectable text return a warning; OCR is not yet integrated. Excel formulas are retained as formulas rather than recalculated. Image extraction preserves original bytes as Base64 in the result.

## Install and test

Requires Python 3.11+.

```bash
python -m pip install -e ".[dev,pdf,excel,images]"
pytest
ruff check src tests
```

Install optional interfaces with `pip install -e ".[api,dev]"`. OCR remains an optional extra and is not yet wired into the processing pipeline.

## OCR and visual understanding

EasyOCR remains a planned supported engine. PaddleOCR and Tesseract are alternatives to benchmark, not assumed replacements. OpenCV is used for image processing, not text recognition.

OCR recognizes text. It does not, by itself, understand a puzzle or diagram. Visual and multimodal understanding must preserve the original visual context and be validated independently.

## Design principles

- One core, multiple adapters.
- Preserve original files and assets.
- Preserve source order, coordinates, and relationships.
- Understand context before separating text and images.
- Never silently invent extracted content or associations.
- Keep heavy engines optional and lazily loaded.
- Send uncertain results for human review.
- Accuracy claims must be supported by benchmark results.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md).

## License

No license has been selected yet. Until a license is added, reuse permissions are not granted by this repository.
