# Architecture

## Boundary rule

The core package owns document processing. CLI, REST, and CSnakes modules are adapters only. They validate transport-specific inputs and delegate to `DocumentIntelligence`; they must not implement extraction themselves.

## Core flow

1. A caller supplies a source path.
2. `DocumentIntelligence` validates that the path exists and is a file.
3. `ExtractorRegistry` selects an engine by file extension.
4. The engine returns the shared `ExtractionResult` contract.
5. The adapter serializes or returns the result.

## Extension contract

Each extractor implements `name`, `extensions`, and `extract(source_path)`. Register new extractors with an `ExtractorRegistry`. Optional engines should be imported lazily or isolated behind optional dependencies so the base package remains lightweight.

## CSnakes

The .NET Creator application calls `docintel.csnakes.extract_document` and `docintel.csnakes.supported_formats` in-process through CSnakes. No API server, HTTP client, or REST dependency is part of this integration.

## Extraction integrity

Results retain source metadata and may include page, sheet, or region references. Warnings communicate uncertainty. OCR is text recognition; it must not be presented as puzzle solving or diagram understanding. Original images should remain unmodified, and semantic associations should be suggestions with confidence and traceability.
