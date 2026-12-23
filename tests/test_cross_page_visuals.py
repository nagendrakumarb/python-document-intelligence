"""Regression tests for cross-page visual fragment association."""
import base64
from dataclasses import replace
from io import BytesIO

import pytest

from docintel.cross_page_visuals import (
    VisualFragment,
    associate_visual_fragments,
)


def _png_bytes(image):
    output = BytesIO()
    image.save(output, format="PNG")
    return base64.b64encode(output.getvalue()).decode("ascii")


def _fragments(first_image, second_image):
    return (
        VisualFragment(
            "page-1-figure", 1, _png_bytes(first_image),
            bounding_box=(80, 90, 520, 760), page_width=600, page_height=800,
        ),
        VisualFragment(
            "page-2-figure", 2, _png_bytes(second_image),
            bounding_box=(80, 35, 520, 710), page_width=600, page_height=800,
        ),
    )


def test_cross_page_overlapping_visual_fragments_reconstruct_with_provenance():
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    pytest.importorskip("cv2")
    import random

    randomizer = random.Random(20261223)
    source = Image.new("RGB", (640, 900), "white")
    draw = ImageDraw.Draw(source)
    for _ in range(180):
        x = randomizer.randrange(0, 640)
        y = randomizer.randrange(0, 900)
        radius = randomizer.randrange(3, 16)
        color = tuple(randomizer.randrange(0, 220) for _ in range(3))
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=color)
    for y in range(0, 900, 45):
        draw.line((0, y, 640, (y * 7) % 900), fill="black", width=2)

    first = source.crop((0, 0, 640, 560))
    second = source.crop((0, 340, 640, 900))
    left, right = _fragments(first, second)

    result = associate_visual_fragments(left, right)

    assert result.status == "reconstructed"
    assert result.composite_base64
    assert result.fragment_ids == ("page-1-figure", "page-2-figure")
    assert result.evidence["inliers"] >= 8
    assert result.confidence > 0.0


def test_adjacent_unrelated_visuals_are_never_automatically_merged():
    Image = pytest.importorskip("PIL.Image")
    pytest.importorskip("cv2")
    import random

    rng_a = random.Random(11)
    rng_b = random.Random(29)
    first = Image.frombytes(
        "RGB", (420, 500),
        bytes(rng_a.randrange(256) for _ in range(420 * 500 * 3)),
    )
    second = Image.frombytes(
        "RGB", (420, 500),
        bytes(rng_b.randrange(256) for _ in range(420 * 500 * 3)),
    )
    left, right = _fragments(first, second)

    result = associate_visual_fragments(left, right)

    assert result.status != "reconstructed"
    assert result.composite_base64 is None
    assert result.requires_human_review is True


def test_nonconsecutive_pages_are_not_associated():
    Image = pytest.importorskip("PIL.Image")
    first = VisualFragment("one", 1, _png_bytes(Image.new("RGB", (10, 10), "white")))
    second = VisualFragment("three", 3, _png_bytes(Image.new("RGB", (10, 10), "white")))

    result = associate_visual_fragments(first, second)

    assert result.status == "unrelated"
    assert result.requires_human_review is False


def test_fragments_outside_opposing_page_edges_are_not_associated():
    Image = pytest.importorskip("PIL.Image")
    first = VisualFragment(
        "one", 1, _png_bytes(Image.new("RGB", (20, 20), "white")),
        bounding_box=(20, 20, 100, 100), page_width=600, page_height=800,
    )
    second = VisualFragment(
        "two", 2, _png_bytes(Image.new("RGB", (20, 20), "white")),
        bounding_box=(20, 250, 100, 350), page_width=600, page_height=800,
    )

    result = associate_visual_fragments(first, second)

    assert result.status == "unrelated"
    assert result.composite_base64 is None

def test_non_overlapping_consecutive_fragments_are_reviewed_not_auto_merged():
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    pytest.importorskip("cv2")
    import random

    rng = random.Random(20261224)
    source = Image.new("RGB", (500, 1000), "white")
    draw = ImageDraw.Draw(source)
    for _ in range(240):
        x = rng.randrange(0, 500)
        y = rng.randrange(0, 1000)
        radius = rng.randrange(2, 12)
        color = tuple(rng.randrange(20, 230) for _ in range(3))
        draw.rectangle((x-radius, y-radius, x+radius, y+radius), fill=color)

    # These are consecutive, non-overlapping pieces of one original visual.
    # Their continuity cannot be proved by overlap matching, so the pipeline
    # must retain both fragments and request review rather than fabricate a join.
    first = source.crop((0, 0, 500, 500))
    second = source.crop((0, 500, 500, 1000))
    left, right = _fragments(first, second)

    result = associate_visual_fragments(left, right)

    assert result.status != "reconstructed"
    assert result.composite_base64 is None
    assert result.fragment_ids == ("page-1-figure", "page-2-figure")
    assert result.requires_human_review is True

def test_rotated_page_fragments_use_feature_geometry_after_edge_check():
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    pytest.importorskip("cv2")
    import random

    rng = random.Random(20261225)
    source = Image.new("RGB", (640, 900), "white")
    draw = ImageDraw.Draw(source)
    for _ in range(220):
        x, y = rng.randrange(640), rng.randrange(900)
        radius = rng.randrange(3, 14)
        draw.ellipse(
            (x-radius, y-radius, x+radius, y+radius),
            fill=tuple(rng.randrange(220) for _ in range(3)),
        )
    first_image = source.crop((0, 0, 640, 560)).rotate(90, expand=True)
    second_image = source.crop((0, 340, 640, 900)).rotate(90, expand=True)
    first, second = _fragments(first_image, second_image)
    first = replace(first, page_rotation=90)
    second = replace(second, page_rotation=90)

    result = associate_visual_fragments(first, second)

    assert result.status == "reconstructed"
    assert result.composite_base64

def test_bottom_left_coordinates_detect_opposing_page_edges():
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    pytest.importorskip("cv2")
    import random

    rng = random.Random(20261226)
    source = Image.new("RGB", (640, 900), "white")
    draw = ImageDraw.Draw(source)
    for _ in range(220):
        x, y = rng.randrange(640), rng.randrange(900)
        radius = rng.randrange(3, 14)
        draw.ellipse(
            (x-radius, y-radius, x+radius, y+radius),
            fill=tuple(rng.randrange(220) for _ in range(3)),
        )
    left_image = source.crop((0, 0, 640, 560))
    right_image = source.crop((0, 340, 640, 900))
    first, second = _fragments(left_image, right_image)
    first = replace(
        first,
        bounding_box=(80, 600, 520, 5),
        coordinate_origin="BOTTOMLEFT",
    )
    second = replace(
        second,
        bounding_box=(80, 795, 520, 200),
        coordinate_origin="BOTTOMLEFT",
    )

    result = associate_visual_fragments(first, second)

    assert result.status == "reconstructed"

