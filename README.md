# Python Document Intelligence

A reusable, domain-independent **Document Intelligence Layer** for local applications. It sits above mature document-processing engines and below applications that interpret documents for a particular domain.

## Architecture

```text
Domain-specific applications
            |
          CSnakes
            |
Document Intelligence Layer
            |
 Unified processing contract
            |
   Docling + specialist engines
            |
 OCR / layout / tables / images
            |
       Source documents
```

The project reuses mature document-processing technology rather than rebuilding generic parsers. Our responsibility is to coordinate those capabilities, preserve document context and provenance, and provide a stable interface to downstream applications.

## Access surfaces

- **Python library** — reusable functionality for Python applications.
- **CLI** — independent terminal interface.
- **REST API** — optional independent HTTP interface.
- **CSnakes** — direct in-process Python integration for local .NET applications.

The .NET Creator calls the same Python core through CSnakes. It does not require an HTTP server or cloud hosting.

## Primary conversion backend

Docling is now the default conversion backend. It supports a broad range of document formats and provides a structured native document representation. We retain the full `DoclingDocument.export_to_dict()` output alongside our normalized result.

Install the package with the Docling extra:

```bash
python -m pip install -e ".[docling]"
```

For development and tests:

```bash
python -m pip install -e ".[dev,docling]"
pytest
ruff check src tests
```

The default service is:

```python
from docintel import DocumentIntelligence

result = DocumentIntelligence().extract("document.pdf")
print(result.full_text)
print(result.native_document)
```

The original lightweight extractors remain available explicitly for migration comparison:

```python
from docintel.core import DocumentIntelligence, LegacyExtractorBackend

legacy = DocumentIntelligence(backend=LegacyExtractorBackend())
result = legacy.extract("document.pdf")
```

Docling's first conversion may download model artifacts. Models can be pre-cached for local/offline use. CI now includes a dedicated real-Docling integration job that installs the Docling extra and converts a generated DOCX without mocking the converter. This is an initial integration gate, not proof of every format, Windows runtime behavior, image-asset preservation, or CSnakes compatibility.

## Design principles

- Domain-neutral document understanding.
- Reuse mature libraries; do not duplicate their mature capabilities.
- Preserve native structure and source provenance alongside normalized data.
- Keep text, visuals and their relationships connected.
- Keep optional specialist engines separate until their value is demonstrated.
- Never silently invent extracted content or associations.
- Report conversion errors and uncertainty.
- Support local execution; cloud hosting is not required.
- Make accuracy claims only from representative benchmarks.

## Current migration status

- Docling is the default service backend.
- The legacy extractor registry remains as an explicit comparison backend.
- Native Docling data is carried into the document context.
- Normalized table results retain per-cell text, grid positions, spans and header flags alongside Markdown and the complete native representation; a real DOCX table verifies cell text, header flags and row coordinates in CI.
- A real DOCX fixture verifies embedded picture extraction and the asset link, plus structured table-cell extraction. Caption text is preserved, but explicit picture-caption association is not exposed by that fixture. Reading-order and hierarchy assertions have been added and are awaiting CI verification.
- Real Docling conversion on representative documents and Windows/CSnakes validation are still pending.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/ROADMAP.md](docs/ROADMAP.md).

## License

No license has been selected yet. Until a license is added, reuse permissions are not granted by this repository.
