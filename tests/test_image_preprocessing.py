from pathlib import Path

import pytest

from docintel.errors import ExtractionError
from docintel.image_preprocessing import (
    CoordinateTransform,
    ImagePreprocessor,
    PreprocessingOptions,
)


def test_coordinate_transform_maps_and_composes_bounding_boxes():
    scale = CoordinateTransform((2, 0, 0, 0, 2, 0))
    shift = CoordinateTransform((1, 0, 5, 0, 1, 7))
    combined = scale.then(shift)

    assert combined.map_point(3, 4) == (11, 15)
    assert combined.map_bounding_box((1, 2, 5, 6)) == (7, 11, 15, 19)


def test_preprocessing_options_validate_without_loading_opencv():
    with pytest.raises(ValueError, match="positive integer"):
        ImagePreprocessor().process("not-needed.png", PreprocessingOptions(max_dimension=0))


def test_missing_opencv_has_install_guidance(monkeypatch, tmp_path: Path):
    image_path = tmp_path / "sample.png"
    image_path.write_bytes(b"image")
    preprocessor = ImagePreprocessor()

    def missing_import(name, *args, **kwargs):
        if name == "cv2":
            raise ImportError("not installed")
        return original_import(name, *args, **kwargs)

    original_import = __import__
    monkeypatch.setattr("builtins.__import__", missing_import)
    with pytest.raises(ExtractionError, match=r"\[opencv\]"):
        preprocessor.process(image_path)
