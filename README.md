# Python Document Intelligence

A modular Python platform for extracting, processing, and structuring information from documents.

## One core, multiple access surfaces

- **Python library** — reusable functionality for Python applications.
- **CLI** — independent terminal interface.
- **REST API** — optional independent HTTP interface.
- **CSnakes** — direct Python integration for the .NET Creator application.

**Important:** .NET Creator must call the Python core through CSnakes. It must not call this product's REST API or require an HTTP server. Every adapter delegates to the same core; processing logic is never duplicated.

## Implemented in the current milestone

- UTF-8 text and Markdown-like file extraction.
- PDF page text extraction and embedded-image extraction using PyMuPDF.
- Excel workbook and worksheet extraction using openpyxl.
- Image metadata extraction and preservation of original image bytes using Pillow.
- Shared extraction result format with source path, page/sheet/region traceability.
- CLI, optional REST API, and CSnakes-compatible Python entrypoints.
- Automated tests and GitHub Actions CI.

PDFs without selectable text return a warning; OCR is a separate upcoming capability. Excel formulas are retained as formulas rather than recalculated. Image extraction preserves the original bytes as Base64 in the result.

## Install and test

Requires Python 3.11+.

Install all currently implemented document engines:

```bash
python -m pip install -e ".[dev,pdf,excel,images]"
pytest
ruff check src tests
```

Install optional interfaces with `pip install -e ".[api,dev]`. Install only the engines you need using the `pdf`, `excel`, and `images` extras.

## Design principles

- One core, multiple adapters.
- Explicit contracts, predictable errors, and source traceability.
- Preserve original files; never silently invent extracted content.
- Heavy engines remain optional.
- Uncertain question/image associations must be reviewable.
- Keep OCR (text recognition) separate from semantic interpretation or puzzle solving.

## Roadmap

1. Core contracts, registry, text extraction, CLI, API, tests and CI.
2. PDF, Excel and image extraction.
3. OCR engine integration (EasyOCR optional).
4. Structured question, option, answer, and explanation extraction.
5. Image classification and reviewable question/image association suggestions.
6. CSnakes runtime compatibility tests, examples, packaging, release automation, and handover documentation.

## License

No license has been selected yet. Until a license is added, reuse permissions are not granted by this repository.
