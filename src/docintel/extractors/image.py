"""Image metadata and original-byte extraction using optional Pillow."""

import base64
from pathlib import Path

from docintel.errors import ExtractionError
from docintel.models import ExtractionResult, metadata_for


class ImageExtractor:
    name = "pillow"
    extensions = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp")

    def extract(self, source_path: str) -> ExtractionResult:
        try:
            from PIL import Image
        except ImportError as exc:
            raise ExtractionError(
                "Image support requires Pillow. Install with: pip install "
                "python-document-intelligence[images]"
            ) from exc

        path = Path(source_path)
        try:
            metadata = metadata_for(path)
            original_bytes = path.read_bytes()
            with Image.open(path) as image:
                image_format = image.format or path.suffix.lstrip(".").upper()
                image_info: dict[str, object] = {
                    "filename": path.name,
                    "media_type": Image.MIME.get(image_format, "application/octet-stream"),
                    "data_base64": base64.b64encode(original_bytes).decode("ascii"),
                    "format": image_format,
                    "width": image.width,
                    "height": image.height,
                    "mode": image.mode,
                    "frame_count": getattr(image, "n_frames", 1),
                }
                image.verify()
        except Exception as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise ExtractionError(f"Could not read image '{source_path}': {exc}") from exc

        return ExtractionResult(
            metadata=metadata,
            content_type="image",
            images=(image_info,),
            engine=self.name,
        )
