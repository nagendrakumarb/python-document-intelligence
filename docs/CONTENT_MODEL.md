# Document content model

## Purpose

The content model is domain-independent. It represents what a document contains and where that content came from, without deciding what it means to a particular industry or application.

## Native representation first

When Docling is used, retain its complete `DoclingDocument` export. It carries the structured document representation, including hierarchy, element labels, reading order, tables, page provenance, and layout information. The package's normalized blocks are an application-friendly index, not a replacement for the native representation.

## Normalized blocks

The stable facade exposes ordered blocks with:

- a stable block identifier and sequence;
- a general kind such as text, image, table, visual, composite, or unknown;
- source page and bounding-box provenance when available;
- extracted text where appropriate;
- engine-specific metadata needed to trace an item to its native representation.

OCR observations must remain linked to their originating visual block when that relationship is available. They must not automatically become unrelated paragraphs.

## Coordinates and ordering

Coordinate values must retain their coordinate-space label. Do not assume PDF points, normalized page coordinates, and image pixels are interchangeable. Sequence numbers provide deterministic traversal order; native layout and hierarchy remain authoritative when available.

## Compatibility

The normalized contract is intentionally compact and stable. Native engine output is retained separately so new engine capabilities can be exposed without continuously redesigning the shared contract.
