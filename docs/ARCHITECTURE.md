# Architecture

## Product boundary

This repository implements a reusable, domain-independent Document Intelligence Layer. It sits above document-format processors and OCR/vision engines, and below applications that apply domain-specific meaning.

Examination, legal, financial, research, business, and records-management applications are downstream consumers. Their domain-specific concepts and workflows do not belong here.

## Processing stack

```text
Domain-specific applications
            |
          CSnakes
            |
Document Intelligence Layer
            |
Unified processing service and stable contracts
            |
Docling native document model + normalized access
            |
Docling and optional specialist engines
            |
       Source documents
```

## Runtime boundary

The Python core owns document conversion coordination, context preservation, and normalized access. CLI, optional REST, and CSnakes modules are adapters only. A local .NET application calls Python in-process through CSnakes; no HTTP server or cloud service is required.

## Backend strategy

Docling is the default conversion backend. It supplies broad format support and a native structured document representation. The complete native export is retained in `ExtractionResult.native_document` and copied into `DocumentContext.native_document`.

The original lightweight extractors are retained behind `LegacyExtractorBackend` solely for compatibility comparisons during migration. They are no longer selected implicitly.

Custom OCR/table pipeline options are currently configured for the PDF pipeline only; other formats use Docling's format defaults. Real integration fixtures currently validate PDF, DOCX, PPTX, XLSX, HTML, Markdown, CSV, standalone raster images and image-only scanned PDFs. This is tested format coverage, not a guarantee of identical feature support across importers. The advertised extension list is a common-format declaration; actual conversion remains dependent on the installed Docling version and its optional dependencies. Invalid source paths are rejected before converter invocation.

Picture pixels are extracted through Docling's documented `PictureItem.get_image(document)` API when available and serialized as PNG data in the normalized image asset collection. The corresponding content block receives the same stable Docling item reference as `asset_id`. PDF picture rendering is enabled by the backend option `generate_picture_images`; the complete native Docling export remains authoritative. A detected picture may still have no rendered pixels, in which case its identity and native metadata are retained without fabricating an asset.

## Responsibilities owned by this layer

- One stable processing entrypoint for all adapters.
- Backend coordination and explicit capability reporting.
- Preservation of native document data alongside normalized blocks.
- Consistent source metadata, warnings and provenance, including the original bounding-box coordinate origin when the selected Docling format pipeline supplies geometry. The tested DOCX pipeline currently emits no bounding boxes; the adapter preserves that absence rather than fabricating coordinates. PDF geometry is verified by a real integration fixture.
- Contextual relationships between text, visuals and tables. The normalized block contract carries typed Docling reference IDs for parent, children, captions, references and footnotes; the native export remains authoritative. A real DOCX fixture verifies that explicit parent-child references survive normalization and resolve to the corresponding normalized blocks. The same fixture confirms that a Word Caption-style paragraph is preserved separately, but the tested Docling conversion does not explicitly link it to the picture. We do not infer that link from layout or adjacency.
- Optional specialist processing only where measurable gaps exist.
- Confidence and human-review hooks without inventing meaning.

## Information integrity

Normalized blocks are a convenient view, not a replacement for the native document. Do not discard native hierarchy, layout, image payloads, reading order, coordinates or provenance during conversion. When the current adapter cannot normalize a native feature faithfully, retain it in the native representation and report the limitation rather than fabricating a relationship.

## Validation boundary

A mocked converter test proves adapter mapping only. It does not prove real Docling conversion. Real-format fixtures and the standard test/Ruff plus Docling integration CI jobs have passed for the formats listed above. Format-specific metadata remains conditional on what the native importer supplies; unsupported or absent metadata must not be fabricated. Windows runtime checks, model-cache/offline checks, and CSnakes integration tests remain separate release gates.
