"""Optional OpenCV image enhancement with source-coordinate tracking."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from docintel.errors import ExtractionError


@dataclass(frozen=True, slots=True)
class CoordinateTransform:
    """Affine transform from original image pixels to processed image pixels."""

    matrix: tuple[float, float, float, float, float, float]

    @classmethod
    def identity(cls) -> "CoordinateTransform":
        return cls((1.0, 0.0, 0.0, 0.0, 1.0, 0.0))

    def map_point(self, x: float, y: float) -> tuple[float, float]:
        a, b, c, d, e, f = self.matrix
        return a * x + b * y + c, d * x + e * y + f

    def map_bounding_box(
        self, box: tuple[float, float, float, float]
    ) -> tuple[float, float, float, float]:
        left, top, right, bottom = box
        points = (
            self.map_point(left, top),
            self.map_point(right, top),
            self.map_point(right, bottom),
            self.map_point(left, bottom),
        )
        xs, ys = zip(*points)
        return min(xs), min(ys), max(xs), max(ys)

    def then(self, following: "CoordinateTransform") -> "CoordinateTransform":
        """Compose transforms in application order: self, then following."""
        a, b, c, d, e, f = self.matrix
        g, h, i, j, k, l = following.matrix
        return CoordinateTransform(
            (
                g * a + h * d,
                g * b + h * e,
                g * c + h * f + i,
                j * a + k * d,
                j * b + k * e,
                j * c + k * f + l,
            )
        )


@dataclass(frozen=True, slots=True)
class PreprocessingOptions:
    """Explicit, reproducible image preparation settings."""

    rotate_degrees: float = 0.0
    auto_deskew: bool = False
    max_deskew_degrees: float = 15.0
    denoise: bool = False
    enhance_contrast: bool = False
    max_dimension: int | None = None
    threshold: bool = False


@dataclass(frozen=True, slots=True)
class PreprocessedImage:
    """Processed pixels plus provenance needed to map OCR boxes to the source."""

    image: Any
    source_path: str
    original_size: tuple[int, int]
    processed_size: tuple[int, int]
    coordinate_transform: CoordinateTransform
    operations: tuple[str, ...]


def _rotation_transform(cv2: Any, width: int, height: int, degrees: float):
    center = (width / 2.0, height / 2.0)
    matrix = cv2.getRotationMatrix2D(center, degrees, 1.0)
    cosine = abs(matrix[0, 0])
    sine = abs(matrix[0, 1])
    new_width = int(round(height * sine + width * cosine))
    new_height = int(round(height * cosine + width * sine))
    matrix[0, 2] += new_width / 2.0 - center[0]
    matrix[1, 2] += new_height / 2.0 - center[1]
    transform = CoordinateTransform(
        tuple(float(value) for value in matrix.flatten())
    )
    return matrix, new_width, new_height, transform


class ImagePreprocessor:
    """Prepare an image for OCR without modifying the source file."""

    def process(
        self,
        source_path: str | Path,
        options: PreprocessingOptions | None = None,
    ) -> PreprocessedImage:
        settings = options or PreprocessingOptions()
        if settings.max_dimension is not None and settings.max_dimension < 1:
            raise ValueError("max_dimension must be a positive integer.")
        if settings.max_deskew_degrees < 0:
            raise ValueError("max_deskew_degrees cannot be negative.")

        path = Path(source_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Image does not exist: {path}")

        try:
            import cv2
        except ImportError as exc:
            raise ExtractionError(
                "OpenCV preprocessing requires the optional dependency. "
                'Install with: pip install "python-document-intelligence[opencv]"'
            ) from exc

        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            raise ExtractionError(f"OpenCV could not decode image: {path}")

        original_height, original_width = image.shape[:2]
        height, width = original_height, original_width
        transform = CoordinateTransform.identity()
        operations: list[str] = []

        def rotate(degrees: float, label: str) -> None:
            nonlocal image, width, height, transform
            if abs(degrees) < 0.01:
                return
            matrix, new_width, new_height, step = _rotation_transform(
                cv2, width, height, degrees
            )
            image = cv2.warpAffine(
                image, matrix, (new_width, new_height),
                flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE,
            )
            transform = transform.then(step)
            width, height = new_width, new_height
            operations.append(label)

        rotate(settings.rotate_degrees, "rotate")
        if settings.auto_deskew:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            _, binary = cv2.threshold(
                gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
            )
            points = cv2.findNonZero(binary)
            if points is not None and len(points) >= 5:
                angle = float(cv2.minAreaRect(points)[-1])
                if angle < -45:
                    angle = -(90 + angle)
                else:
                    angle = -angle
                if 0.05 <= abs(angle) <= settings.max_deskew_degrees:
                    rotate(angle, "auto_deskew")

        if settings.denoise:
            image = cv2.medianBlur(image, 3)
            operations.append("median_denoise")
        if settings.enhance_contrast:
            lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
            lightness, channel_a, channel_b = cv2.split(lab)
            lightness = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(
                lightness
            )
            image = cv2.cvtColor(
                cv2.merge((lightness, channel_a, channel_b)), cv2.COLOR_LAB2BGR
            )
            operations.append("clahe_contrast")
        if settings.max_dimension is not None and max(width, height) > settings.max_dimension:
            scale = settings.max_dimension / max(width, height)
            new_width = max(1, int(round(width * scale)))
            new_height = max(1, int(round(height * scale)))
            image = cv2.resize(
                image, (new_width, new_height), interpolation=cv2.INTER_AREA
            )
            step = CoordinateTransform(
                (new_width / width, 0.0, 0.0, 0.0, new_height / height, 0.0)
            )
            transform = transform.then(step)
            width, height = new_width, new_height
            operations.append("resize")
        if settings.threshold:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            image = cv2.adaptiveThreshold(
                gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY, 31, 11,
            )
            operations.append("adaptive_threshold")

        return PreprocessedImage(
            image=image,
            source_path=str(path),
            original_size=(original_width, original_height),
            processed_size=(width, height),
            coordinate_transform=transform,
            operations=tuple(operations),
        )
