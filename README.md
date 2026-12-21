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
- **REST API** — a possible future access surface; API implementation is currently deferred.
- **CSnakes** — direct in-process Python integration for local .NET applications; this is the active integration priority.

A .NET application can call the same Python core in-process through CSnakes. An HTTP server or cloud hosting is not required.

### Direct CSnakes bridge

The docintel.csnakes_adapter module provides a small, versioned JSON contract for the in-process caller:

- get_capabilities_json() reports the core version and supported extensions.
- extract_document_json(path) runs the shared document manager, attaches EasyOCR observations to their originating visual blocks when image assets are available, and returns extraction, processing decisions and conservative OCR confidence assessments as JSON.
- Errors are returned in a structured success=false error envelope. Successful results use success=true with the result payload.

This is a Python-callable integration boundary, not an HTTP API. The .NET caller is responsible for interpreting the domain-neutral extraction result for its own workflow.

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

Docling's first conversion may download model artifacts. Models can be pre-cached for local/offline use. The real-Docling CI integration job validates PDF, DOCX, PPTX, XLSX, HTML, Markdown, CSV, standalone raster-image OCR and image-only scanned-PDF OCR. These are fixture-based integration checks, not a claim that every feature of every format is normalized identically. Format pipelines expose different metadata: for example, the tested DOCX pipeline emits no page geometry, and its caption text is not explicitly linked to the picture. The backend preserves native Docling output and does not synthesize missing relationships or provenance.


## Progressive source discovery

Local pipelines can use one format-neutral entry point to scan supported sources incrementally:

```python
from docintel import iter_document_source_units

for unit in iter_document_source_units("report.docx"):
    # Each unit keeps its source location, native blocks, tables and images.
    process(unit)
```

The dispatcher currently routes PDF to ordered page-content blocks; DOCX to ordered
paragraph/table blocks; PPTX to slides; XLSX/XLSM and CSV to logical rows; TXT and
Markdown to bounded text chunks; and standalone raster images to visual-first
units. It does not assume that a document contains questions. Unsupported legacy
formats fail explicitly rather than being silently misrouted. The caller can
supply a Docling backend for PDF and a text chunk size for plain-text sources.

Table blocks from Docling, CSV, Excel, Word and PowerPoint are exposed by
`ContentInterpreter` through the same versioned cell-grid shape while retaining
source-specific attributes. Header semantics are marked only where the source
provides them (CSV/Excel column names); other tables remain explicitly
unspecified rather than having their first row guessed as a header.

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

## Current status

- **Set 1 — Document structure and context preservation:** complete.
- **Set 2 — Real document-format coverage:** complete. The latest standard test/Ruff and real-Docling integration jobs both passed.
- **Set 3 — OCR, image intelligence and accuracy:** the synthetic benchmark and real mixed-DOCX EasyOCR integration test are verified. Multilingual and difficult real-scan accuracy remain explicitly unvalidated. The manager-level OCR orchestration and confidence bridge passed unit tests, Ruff, real EasyOCR and Docling integration jobs in GitHub Actions run 50612173169.
- Docling is the default service backend; legacy extractors remain explicit comparison-only.
- The real mixed-document OCR integration test passed in GitHub Actions run `50609501761`. This verifies the OCR path and preservation of visual/text context, not broad multilingual or production accuracy.
- API implementation and hosting are deferred. The immediate integration target is direct in-process CSnakes use from local Creator; the versioned Python bridge is implemented and its standard tests/Ruff checks passed in GitHub Actions run 50612173169.
- Native Docling data, normalized table cells, image assets, hierarchy and available provenance are preserved. Missing importer metadata is not fabricated.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/ROADMAP.md](docs/ROADMAP.md).

## License

This project is licensed under the **Apache License 2.0**. See [LICENSE](LICENSE).

The license applies to this repository's original project code and documentation. Third-party libraries, models and other bundled or downloaded components remain subject to their own licenses and terms.
