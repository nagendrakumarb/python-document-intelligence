# Architecture

## Boundary rule

The Python core owns document processing. CLI, REST, and CSnakes modules are adapters only. The local .NET Creator calls Python through CSnakes and does not need the REST API.

## Preserve context before interpreting

A puzzle, chart, labelled diagram, or illustrated instruction may only be understood by considering words, shapes, positions, and visual relationships together.

1. Preserve the original source and extracted assets.
2. Retain page, sheet, region, and coordinate provenance.
3. Represent content as ordered blocks.
4. Keep OCR observations attached to the visual block from which they were recognized.
5. Use text, visual, table, or multimodal processing as appropriate.
6. Escalate uncertainty for human review.

## Manager responsibilities

- **Document Intelligence Manager:** coordinates extraction and processing plans.
- **Source/Extraction layer:** identifies formats and invokes native extractors.
- **Normalization layer:** creates ordered, source-traceable content blocks.
- **Contextual Processing Manager:** proposes text, OCR, visual, table, or multimodal routes.
- **OCR Manager:** routes recognition to interchangeable engines and attaches observations to their source blocks.
- **Image Intelligence Manager:** analyzes visual content while preserving assets and coordinates.
- **Content/Question Intelligence:** identifies questions, options, answers, explanations, and relationships.
- **Validation Manager:** reports confidence, omissions, conflicts, and human-review needs.

## OCR engine contract

The OCREngine protocol defines a common recognize(source_path) contract. EasyOCREngine is the first adapter and loads EasyOCR only when recognition is requested. It converts EasyOCR polygons into left, top, right, bottom image-pixel bounding boxes and retains confidence and engine identity.

OCRManager returns an OCRResult and can attach observations to image, visual, or composite ContentBlock instances. It returns a new immutable block while retaining the original block ID, asset ID, source location, and existing observations. Non-visual blocks are rejected.

EasyOCR is optional. The base package and normal CI do not install its heavy runtime dependencies or download recognition models. PaddleOCR and Tesseract are future adapters, not currently integrated.

## Extraction integrity

Original source files and image bytes are never overwritten. OCR output is an observation, not a replacement for the source image. OCR alone does not understand diagrams or solve puzzles. Semantic associations require evidence, confidence, and review when uncertain.
