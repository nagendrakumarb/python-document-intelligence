# Architecture

## Product boundary

This repository implements a reusable, domain-independent Document Intelligence Layer. It sits above document-format parsers and OCR/vision engines, and below applications that apply domain-specific meaning.

Examples of downstream consumers include examination, legal, financial, research, business, and records-management applications. Domain-specific concepts and workflows do not belong in this repository.

## Processing stack

```text
Domain-specific applications
            |
   Document Intelligence Layer
            |
  Native document model + stable facade
            |
 Docling and other mature integrations
            |
 OCR / layout / table / vision engines
            |
       Source documents
```

## Boundary rule

The Python core owns document conversion, structure preservation, and normalized access. CLI, optional REST, and CSnakes modules are adapters only. A local .NET application can call Python in-process through CSnakes; no HTTP server is required.

## Reuse before reinvention

Docling is the primary candidate for general document conversion because it already provides multi-format parsing, layout analysis, reading order, table structure, OCR integration, provenance, and a structured DoclingDocument representation. Our layer should preserve and expose that native representation rather than rebuilding equivalent parsers or flattening it prematurely.

The Docling integration is optional during migration so existing users and lightweight CI environments are not forced to install its large model/runtime dependencies. The adapter is isolated and testable without downloading models. The next migration step is to make Docling the default backend after representative-format parity and Windows runtime checks.

## Domain-neutral responsibilities

- Identify and convert supported document formats.
- Preserve native structure, hierarchy, reading order, tables, images, and provenance.
- Provide OCR through interchangeable engines supported by the underlying processor.
- Preserve original assets and coordinate systems.
- Expose a stable, serializable application-facing contract while retaining the native model.
- Report conversion errors, warnings, uncertainty, and source traceability.
- Allow optional image preprocessing or vision integrations only where benchmarks show a real gap.

## Integration contracts

- **DoclingBackend:** optional adapter over Docling's DocumentConverter and DoclingDocument.
- **DocumentIntelligence:** shared application service used by all access adapters.
- **CSnakes:** direct in-process entrypoints; no HTTP dependency.
- **CLI / REST:** optional access surfaces over the same service.

## Accuracy and integrity

Extraction output is evidence, not guaranteed truth. Keep source locations and original content available. Do not silently invent text, associations, or document meaning. Accuracy claims require representative benchmarks and human-review paths for uncertain output.
