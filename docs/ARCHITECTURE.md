# Architecture

## Boundary rule

The Python core owns document processing. CLI, REST, and CSnakes modules are adapters only. The local .NET Creator calls Python through CSnakes and does not need the REST API.

## Preserve context before interpreting

A puzzle, chart, labelled diagram, or illustrated instruction may only be understood by considering words, shapes, positions, and visual relationships. Preserve original assets and source coordinates; keep OCR observations attached to their originating visual blocks.

## Manager responsibilities

- **Document Intelligence Manager:** coordinates extraction and processing plans.
- **Source/Extraction layer:** identifies formats and invokes native extractors.
- **Normalization layer:** creates ordered, source-traceable content blocks.
- **Contextual Processing Manager:** proposes text, OCR, visual, table, or multimodal routes.
- **OCR Manager:** routes recognition to interchangeable engines and attaches observations to source blocks.
- **Image Preprocessing Manager:** prepares OCR input while tracking geometric coordinate changes.
- **Image Intelligence Manager:** analyzes visual content while preserving assets and coordinates.
- **Content/Question Intelligence:** identifies questions, options, answers, explanations, and relationships.
- **Validation Manager:** reports confidence, omissions, conflicts, and human-review needs.

## OCR engine contract

The OCREngine protocol defines a common recognize(source_path) contract. EasyOCREngine is the first adapter and loads EasyOCR only when recognition is requested. It returns text, confidence, engine identity, and image-pixel bounding boxes. OCRManager attaches observations to image, visual, or composite blocks without replacing their original asset or provenance.

## Image preprocessing

ImagePreprocessor is an optional OpenCV adapter. It supports explicit rotation, automatic deskew, median denoising, CLAHE contrast enhancement, resizing to a maximum dimension, and adaptive thresholding. It returns processed pixels in memory and never overwrites the source.

CoordinateTransform stores a 2D affine mapping from original image pixels to processed pixels. Rotation, deskew, and resizing are composed in operation order. OCR bounding boxes detected on the processed image can be mapped back to source coordinates. Photometric operations (denoising, contrast, thresholding) do not alter geometry.

OpenCV is an optional dependency installed through the `opencv` extra. The base package and standard CI do not install it. EasyOCR, PaddleOCR, and Tesseract remain separately managed OCR engines; preprocessing is not itself OCR.

## Extraction integrity

OCR output is an observation, not a replacement for the source image. OCR alone does not understand diagrams or solve puzzles. Semantic associations require evidence, confidence, and review when uncertain.
