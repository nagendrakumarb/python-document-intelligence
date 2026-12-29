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


### Cross-page visual continuity

PDF page boundaries are not assumed to be logical visual boundaries. The progressive
PDF reader keeps one page of look-ahead and associates visual fragments across
consecutive pages while retaining the original page/block units.

The reconstruction path uses two independent evidence routes:

- **Exact embedded-image recovery:** when both pages reference the same PDF image
  object, the placements must overflow opposing page edges, align horizontally,
  share the same image transform, and meet at the same source-image coordinate.
  The original embedded image is then recovered rather than approximating it
  from page screenshots.
- **Raster-fragment registration:** when page extraction supplies separate image
  fragments with detectable overlap, OpenCV feature matching and a RANSAC
  homography must establish a stable geometric relationship before a composite
  is produced.

Install the optional image-processing extra to enable both Pillow and the
headless OpenCV registration engine:

```bash
python -m pip install -e ".[images]"
```

Page adjacency alone never triggers a merge. If fragments are plausibly related
but overlap/identity evidence is insufficient (including separately rasterized
non-overlapping fragments), the stream emits a review-required association and
keeps both originals intact. Source page IDs, fragment IDs, geometry, confidence
and reconstruction evidence travel with the logical visual. A resumed scan reads
the preceding page as context without replaying its completed source units.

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

- **Set 1 — Incremental processing engine:** complete. Bounded producer/handler queue, durable pending-task ledger, atomic per-record checkpoints, stable IDs and resume/replay behavior are implemented.
- **Set 2 — Progressive source extraction:** complete for the registered adapters: PDF, DOCX, PPTX, XLSX/XLSM, CSV, TXT/Markdown and visual-first standalone images. A common dispatcher routes each source to its native unit boundary.
- **Set 3 — Format-neutral interpretation:** complete baseline. Generic content records, relationships, semantic roles, section hierarchy and normalized table grids are available. Docling/CSV/Excel/Word/PowerPoint table data share a versioned cell-grid shape without guessed headers.
- **OCR baseline:** EasyOCR, optional OpenCV preprocessing, visual-block attachment and conservative confidence/review assessments are implemented. Broader multilingual, handwriting and difficult real-scan accuracy validation remains open.
- **P1 — Cross-page visual reconstruction:** implementation complete. Exact embedded-image recovery and evidence-gated raster-fragment registration are implemented, with SIFT feature matching and ORB fallback. Ambiguous fragments remain separate and require review; original fragments, provenance and coordinates are preserved.
- **Set 4 — CSnakes and Creator integration:** integration implementation and Windows CI runtime smoke test are passing. Creator consumes progressive events for PDF, DOCX, PPTX, XLSX/XLSM, CSV and text/Markdown; its JSONL reader uses a byte-offset tailer. Task Center supports live review/editing while extraction continues, local draft persistence, visual-only review and checkpoint replay. The validated Python core is pinned in ProfessionalHub branch `completion/professionalhub-final`; interactive Windows acceptance with representative real documents remains pending.
- **Set 5 — Production acceptance and release:** not complete. The remaining gate is local Windows Creator acceptance: first-use provisioning, representative real documents, embedded-image OCR association, draft persistence, stop/resume without duplicates, stale-source rejection, and explicit approval before import.
- **Deferred:** no HTTP server, REST API, Cloudflare hosting or Blazor WebAssembly/Python integration is active. ProfessionalHub's Blazor WebAssembly application remains Python-free.

Latest verification evidence:
- Latest Python CI: commit `e0585a622c640781c8df59338ae235ab49ba11ee`, GitHub Actions run `51290499812` (run #527) — all three jobs passed: standard tests + Ruff, Docling integration, and real OCR integration.
- Cross-page visual reconstruction is covered by the current standard test suite; the latest change adds rotation/scale-tolerant SIFT matching with ORB fallback.
- Generic pipeline and CSnakes JSONL bridge tests passed with all Python CI jobs on commit `73e42e4` (run `50810628924`).
- ProfessionalHub Creator CI run `51113108013` passed on `completion/professionalhub-final`, including Creator restore, Engine tests, application workflow tests, Windows desktop build/package, and a Windows in-process CSnakes runtime test that exercises text and PDF extraction. This is a runtime smoke test, not a full interactive desktop acceptance test. Real-document Task Center workflows, first-use provisioning and embedded-image OCR remain open.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/ROADMAP.md](docs/ROADMAP.md).

## License

This project is licensed under the **Apache License 2.0**. See [LICENSE](LICENSE).

The license applies to this repository's original project code and documentation. Third-party libraries, models and other bundled or downloaded components remain subject to their own licenses and terms.

## Optional local visual understanding

The core library keeps original image assets and provenance. An optional vision-language
provider can add a structured description of visible text, visual structure, and relationships
without replacing the source image or generating answers.

Install the optional runtime:

```powershell
pip install "python-document-intelligence[vision]"
```

Provide a compatible Qwen2.5-VL-3B-Instruct GGUF model and its matching multimodal projector
(`mmproj`) file separately. Model weights are intentionally not downloaded automatically or
stored in this repository. The supported `llama-cpp-python` multimodal handler is documented
in its [multimodal setup guide](https://llama-cpp-python.readthedocs.io/en/stable/).

For the in-process CSnakes adapter, configure these environment variables in the local Creator
runtime:

- `DOCINTEL_VISION_MODEL_PATH`: absolute path to the Qwen GGUF model.
- `DOCINTEL_VISION_MMPROJ_PATH`: absolute path to its matching mmproj file.
- `DOCINTEL_VISION_GPU_LAYERS`: optional GPU offload layer count (defaults to `12`; reduce
  this if the GPU runs out of memory).

Visual analysis is enabled only when both model paths are configured. If it is not configured,
the existing extraction and EasyOCR behavior continues unchanged. If inference fails, the
original image remains available and a warning is included in the analysis. The model output
is explicitly treated as an observation requiring review when classification or interpretation
is uncertain. It is not an answer-generation component.


### Validate the local Windows runtime

Before connecting vision inference to Creator, run a real local image through the diagnostic. No model is downloaded by the script.

Use the official `ggml-org/Qwen2.5-VL-3B-Instruct-GGUF` repository and keep the matching files together:
- `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf` (approximately 1.93 GB).
- `mmproj-Qwen2.5-VL-3B-Instruct-f16.gguf` (approximately 1.34 GB).

For NVIDIA acceleration, install a CUDA-enabled `llama-cpp-python` wheel compatible with the installed NVIDIA driver and Python version, following the official [CUDA wheel instructions](https://llama-cpp-python.readthedocs.io/en/latest/). The published prebuilt-wheel guidance currently lists Python 3.10–3.12 and CUDA wheel indexes such as `cu121`, `cu124`, and newer supported variants. Check `nvidia-smi` first; do not assume a CUDA version from the GPU model alone.

From the repository root, after installing the compatible wheel and project:

```powershell
python scripts/diagnose_vision.py --model "D:\\Models\\Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf" --mmproj "D:\\Models\\mmproj-Qwen2.5-VL-3B-Instruct-f16.gguf" --image "D:\\Tests\\vision-sample.png" --gpu-layers 12
```

The diagnostic reports Python/runtime versions, NVIDIA driver information when available, file sizes, inference duration, and the model's structured observation. It exits non-zero and prints the native error if initialization or inference fails. Run it locally: the image and model stay on the machine.
