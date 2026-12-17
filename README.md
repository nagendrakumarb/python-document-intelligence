# Python Document Intelligence

A modular Python platform for extracting, processing, and structuring information from documents.

## One core, multiple access surfaces

- **Python library** — reusable functionality for Python applications.
- **CLI** — independent terminal interface.
- **REST API** — optional independent HTTP interface.
- **CSnakes** — direct Python integration for the .NET Creator application.

**Important:** .NET Creator must call the Python core through CSnakes. It must not call this product's REST API or require an HTTP server. Every adapter delegates to the same core; processing logic is never duplicated.

```text
Python apps ───────┐
CLI ───────────────┤
REST API ──────────┼──> Python Document Intelligence Core
.NET Creator ─CSnakes┘             │
                          Extractors / OCR / Intelligence
```

## Initial capabilities

The first implementation establishes a typed extraction contract, a registry-based extractor architecture, a working text-file extractor, CLI, optional FastAPI adapter, and automated tests. PDF, spreadsheet, image, OCR, question intelligence, and richer image association engines are planned as modular additions.

## Install and test

Requires Python 3.11+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
```

Install optional interfaces with `pip install -e ".[api,dev]"`.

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
4. Question/option/answer extraction with source traceability.
5. Image classification and association suggestions.
6. CSnakes entrypoints, examples, packaging and handover documentation.

## License

No license has been selected yet. Until a license is added, reuse permissions are not granted by this repository.
