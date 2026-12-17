# Architecture

## Boundary rule

The Python core owns document processing. CLI, REST, and CSnakes modules are adapters only. They validate transport-specific inputs and delegate to the same core. The .NET Creator calls the Python package in-process through CSnakes; it does not call the REST API.

## Core principle: preserve context before interpreting content

A puzzle, chart, labelled diagram, or illustrated instruction may only be understood by considering words, shapes, positions, and visual relationships together. The system must not split text and images merely because OCR can recognize text in an image.

1. Preserve the original source and extracted assets.
2. Retain page, sheet, region, and coordinate provenance.
3. Represent content as ordered blocks.
4. Keep OCR observations attached to the visual block from which they were recognized.
5. Decide whether to process content as text, image, table, or a multimodal combination.
6. Escalate uncertainty for human review rather than silently discarding context or inventing relationships.

## Manager responsibilities

- **Document Intelligence Manager:** orchestrates the workflow and owns the processing plan.
- **Source/Extraction layer:** identifies formats and invokes native extractors.
- **Normalization layer:** creates ordered, source-traceable content blocks.
- **Contextual/Multimodal Understanding Manager:** decides whether content should remain unified or be processed through text, visual, or multimodal paths.
- **OCR Manager:** routes text recognition to engines such as EasyOCR, PaddleOCR, or Tesseract. OCR recognizes text; it does not solve puzzles or independently understand diagrams.
- **Image Intelligence Manager:** analyzes visual content while preserving original assets and coordinates.
- **Content/Question Intelligence:** identifies questions, options, answers, explanations, and relationships.
- **Validation Manager:** reports confidence, missing information, conflicts, and items requiring human correction.

## Content model and processing manager

`ContentBlock` is the normalized unit. A visual block can retain its original image asset and have `TextObservation` entries attached to it. This prevents recognized labels or words from being detached from the image that gives them meaning.

`DocumentIntelligenceManager` coordinates extraction and planning. `ContextualProcessingManager` currently applies conservative deterministic routing rules. This is an initial policy layer, not yet an AI vision model or autonomous semantic decision-maker.

`ProcessingPlan` contains proposed actions and rationales. It is a plan, not a claim that the analysis has already been performed. Processing decisions must remain traceable and reviewable.

## Engine selection

The manager will choose processing based on observed content and task requirements, not file extension alone. A PDF may contain native text, scanned pages, diagrams, or mixtures of these. Native extraction, OCR, image analysis, and multimodal interpretation can therefore coexist within one document.

EasyOCR remains a planned supported OCR engine. PaddleOCR and Tesseract are alternatives to benchmark, not replacements chosen by assumption. OpenCV is an image-processing toolkit, not an OCR engine.

## Optional dependencies

Heavy engines must remain optional and be loaded lazily. The base package and native text/document extraction should remain usable without installing OCR or vision models.

## Extraction integrity

Original source files and image bytes are never overwritten. OCR output is an observation with engine, confidence, and coordinates where available. Semantic associations are suggestions with evidence and confidence; uncertain results are sent for review.
