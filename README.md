# Python Document Intelligence

A reusable, domain-independent **Document Intelligence Layer** for local applications. It sits above document parsers and OCR/vision engines, and below applications that need to interpret documents for a particular domain.

## Architecture

```text
Domain-specific applications
            |
   Document Intelligence Layer
            |
     Docling / other engines
            |
 OCR / layout / tables / vision
            |
       Source documents
```

The project reuses mature document-processing technology instead of rebuilding generic parsers. Its responsibility is to coordinate those capabilities, preserve structure and provenance, and provide a stable interface to applications.

## Access surfaces

- **Python library** — reusable functionality for Python applications.
- **CLI** — independent terminal interface.
- **REST API** — optional independent HTTP interface.
- **CSnakes** — direct in-process Python integration for local .NET applications.

The .NET Creator can call the Python core through CSnakes. It does not require an HTTP server or cloud hosting.

## Docling foundation (migration in progress)

The optional Docling adapter uses the current Docling v2 `DocumentConverter` and retains the complete `DoclingDocument.export_to_dict()` result alongside normalized blocks. This avoids discarding native hierarchy, tables, layout, and provenance.

Install the adapter:

```bash
python -m pip install -e ".[docling]"
```

Install Docling with its EasyOCR integration:

```bash
python -m pip install -e ".[docling-easyocr]"
```

Example:

```python
from docintel.docling_backend import DoclingBackend, DoclingOptions

backend = DoclingBackend(
    DoclingOptions(ocr_engine="easyocr", languages=("en",))
)
result = backend.extract("document.pdf")
print(result.full_text)
print(result.native_document)  # complete DoclingDocument dictionary
```

The first conversion may download model artifacts. Models can be pre-cached for local/offline use. The adapter is optional while we validate Windows compatibility, representative document formats, model/runtime requirements, and extraction quality. It is not yet the default backend.

## Existing capabilities

The legacy lightweight extraction path currently supports text, PDF, Excel, and common image formats. It remains during the Docling migration so we can compare outputs before removing duplicate implementations.

## Design principles

- Domain-neutral document understanding.
- Reuse mature libraries; do not duplicate their mature capabilities.
- Preserve original content, hierarchy, reading order, coordinates, and provenance.
- Keep heavy engines optional and lazily loaded.
- Never silently invent extracted content or associations.
- Report uncertainty and support human review.
- Support local execution; cloud hosting is not required.
- Make accuracy claims only from benchmark results.

## Install and test

Requires Python 3.11+ for the current package configuration.

```bash
python -m pip install -e ".[dev,pdf,excel,images]"
pytest
ruff check src tests
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/ROADMAP.md](docs/ROADMAP.md).

## License

No license has been selected yet. Until a license is added, reuse permissions are not granted by this repository.
