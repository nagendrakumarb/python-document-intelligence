"""Conservative cross-page visual-fragment association and reconstruction.

The module is deliberately domain-neutral. It never treats page adjacency alone
as proof that two pictures belong together. Only geometrically supported visual
overlap is eligible for automatic reconstruction; weaker candidates remain
review items with both source fragments intact.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from io import BytesIO
from typing import Any


@dataclass(frozen=True, slots=True)
class VisualFragment:
    """A visual asset and its original page-level provenance."""

    fragment_id: str
    page_number: int
    data_base64: str
    bounding_box: tuple[float, float, float, float] | None = None
    page_width: float | None = None
    page_height: float | None = None
    coordinate_origin: str | None = None
    page_rotation: int = 0


@dataclass(frozen=True, slots=True)
class VisualAssociation:
    """An evidence-backed relationship between consecutive-page fragments."""

    status: str
    confidence: float
    fragment_ids: tuple[str, ...]
    reason: str
    composite_base64: str | None = None
    media_type: str = "image/png"
    evidence: dict[str, Any] | None = None
    requires_human_review: bool = True


def _decode_image(data_base64: str) -> Any:
    try:
        from PIL import Image
    except ImportError as exc:
        raise ImportError(
            "Cross-page visual reconstruction requires Pillow. "
            "Install with: pip install python-document-intelligence[images]"
        ) from exc
    try:
        raw = base64.b64decode(data_base64, validate=True)
        image = Image.open(BytesIO(raw))
        image.load()
        return image.convert("RGB")
    except Exception as exc:
        raise ValueError(f"Invalid visual fragment image: {exc}") from exc


def _page_edge_candidate(
    first: VisualFragment, second: VisualFragment, edge_fraction: float
) -> bool:
    if second.page_number != first.page_number + 1:
        return False
    if first.bounding_box is None or second.bounding_box is None:
        return True
    if first.page_height is None or second.page_height is None:
        return True
    if first.page_rotation % 360 or second.page_rotation % 360:
        # A rotated page changes which displayed edge contains the continuation.
        # Require both fragments to touch a page edge, then let feature geometry
        # decide; do not infer a merge from rotated page adjacency.
        def touches_edge(fragment: VisualFragment) -> bool:
            if fragment.bounding_box is None or not fragment.page_width or not fragment.page_height:
                return True
            left, top, right, bottom = fragment.bounding_box
            width, height = fragment.page_width, fragment.page_height
            return min(
                left / width, (width - right) / width,
                top / height, (height - bottom) / height,
            ) <= edge_fraction
        return touches_edge(first) and touches_edge(second)
    origin = (first.coordinate_origin or second.coordinate_origin or "").upper()
    if "BOTTOMLEFT" in origin or "BOTTOM_LEFT" in origin:
        # Docling bottom-left coordinates: the lower edge has a small y value.
        first_edge = first.bounding_box[3] / first.page_height
        second_edge = second.bounding_box[1] / second.page_height
        return first_edge <= edge_fraction and second_edge >= 1.0 - edge_fraction
    # Top-left coordinates: the lower edge has a large y value.
    first_edge = first.bounding_box[3] / first.page_height
    second_edge = second.bounding_box[1] / second.page_height
    return first_edge >= 1.0 - edge_fraction and second_edge <= edge_fraction


def associate_visual_fragments(
    first: VisualFragment,
    second: VisualFragment,
    *,
    edge_fraction: float = 0.18,
    minimum_matches: int = 12,
    minimum_inliers: int = 8,
    minimum_inlier_ratio: float = 0.55,
    maximum_reprojection_error: float = 4.0,
) -> VisualAssociation:
    """Assess two consecutive-page images without merging on adjacency alone.

    Automatic reconstruction requires a reproducible feature-overlap transform.
    Images that look positionally plausible but lack overlap evidence are
    returned as review candidates, never silently joined.
    """
    ids = (first.fragment_id, second.fragment_id)
    if second.page_number != first.page_number + 1:
        return VisualAssociation(
            "unrelated", 0.0, ids, "Fragments are not on consecutive pages.",
            requires_human_review=False,
        )
    if not _page_edge_candidate(first, second, edge_fraction):
        return VisualAssociation(
            "unrelated", 0.0, ids,
            "The fragments do not occupy opposing page-boundary regions.",
            requires_human_review=False,
        )

    image_a = _decode_image(first.data_base64)
    image_b = _decode_image(second.data_base64)
    try:
        import cv2
        import numpy as np
    except ImportError:
        return VisualAssociation(
            "review_required", 0.0, ids,
            "Visual overlap analysis requires the optional OpenCV dependency; "
            "the original fragments are retained without merging.",
            evidence={"analysis": "unavailable"},
        )

    gray_a = cv2.cvtColor(np.asarray(image_a), cv2.COLOR_RGB2GRAY)
    gray_b = cv2.cvtColor(np.asarray(image_b), cv2.COLOR_RGB2GRAY)
    # SIFT is rotation- and scale-invariant and is materially more reliable for
    # page fragments that have been independently rotated or rasterized at
    # different scales. Keep ORB as a compatibility fallback for older builds.
    if hasattr(cv2, "SIFT_create"):
        detector = cv2.SIFT_create(nfeatures=5000, contrastThreshold=0.025)
        norm = cv2.NORM_L2
        ratio_threshold = 0.78
        detector_name = "SIFT"
    else:
        detector = cv2.ORB_create(nfeatures=6000, scaleFactor=1.2, nlevels=10)
        norm = cv2.NORM_HAMMING
        ratio_threshold = 0.80
        detector_name = "ORB"
    key_a, desc_a = detector.detectAndCompute(gray_a, None)
    key_b, desc_b = detector.detectAndCompute(gray_b, None)
    if desc_a is None or desc_b is None or len(key_a) < minimum_matches or len(key_b) < minimum_matches:
        return VisualAssociation(
            "review_required", 0.0, ids,
            "Insufficient distinctive visual features to prove or reject continuity.",
            evidence={
                "feature_detector": detector_name,
                "feature_count_first": len(key_a),
                "feature_count_second": len(key_b),
            },
        )

    matcher = cv2.BFMatcher(norm)
    pairs = matcher.knnMatch(desc_a, desc_b, k=2)
    good = [
        left for pair in pairs if len(pair) == 2
        for left, right in [pair]
        if left.distance < ratio_threshold * right.distance
    ]
    if len(good) < minimum_matches:
        return VisualAssociation(
            "review_required", 0.0, ids,
            "No reliable overlapping-feature pattern was found; fragments remain separate.",
            evidence={"good_matches": len(good)},
        )

    points_a = np.float32([key_a[item.queryIdx].pt for item in good]).reshape(-1, 1, 2)
    points_b = np.float32([key_b[item.trainIdx].pt for item in good]).reshape(-1, 1, 2)
    transform, mask = cv2.findHomography(points_b, points_a, cv2.RANSAC, 4.0)
    if transform is None or mask is None:
        return VisualAssociation(
            "review_required", 0.0, ids,
            "Feature matches did not produce a stable geometric transform.",
            evidence={"good_matches": len(good)},
        )

    inliers = int(mask.ravel().sum())
    ratio = inliers / len(good)
    projected = cv2.perspectiveTransform(points_b, transform)
    errors = np.linalg.norm(projected.reshape(-1, 2) - points_a.reshape(-1, 2), axis=1)
    inlier_errors = errors[mask.ravel().astype(bool)]
    reprojection_error = float(np.median(inlier_errors)) if len(inlier_errors) else float("inf")
    evidence = {
        "good_matches": len(good),
        "inliers": inliers,
        "inlier_ratio": ratio,
        "median_reprojection_error": reprojection_error,
    }
    if (
        inliers < minimum_inliers
        or ratio < minimum_inlier_ratio
        or reprojection_error > maximum_reprojection_error
    ):
        return VisualAssociation(
            "review_required", min(0.49, ratio),
            ids, "Visual overlap evidence is below the automatic reconstruction threshold.",
            evidence=evidence,
        )

    height_a, width_a = gray_a.shape
    height_b, width_b = gray_b.shape
    corners_b = np.float32(
        [[0, 0], [0, height_b], [width_b, height_b], [width_b, 0]]
    ).reshape(-1, 1, 2)
    warped_corners_b = cv2.perspectiveTransform(corners_b, transform)
    corners_a = np.float32(
        [[0, 0], [0, height_a], [width_a, height_a], [width_a, 0]]
    ).reshape(-1, 1, 2)
    all_corners = np.concatenate((corners_a, warped_corners_b), axis=0)
    x_min, y_min = np.floor(all_corners.min(axis=0).ravel()).astype(int)
    x_max, y_max = np.ceil(all_corners.max(axis=0).ravel()).astype(int)
    canvas_width, canvas_height = int(x_max - x_min), int(y_max - y_min)
    if canvas_width <= 0 or canvas_height <= 0 or canvas_width * canvas_height > 100_000_000:
        return VisualAssociation(
            "review_required", ratio, ids,
            "The estimated composite canvas is invalid or exceeds the safety limit.",
            evidence=evidence,
        )

    offset = np.array([[1, 0, -x_min], [0, 1, -y_min], [0, 0, 1]], dtype=np.float64)
    warped_b = cv2.warpPerspective(np.asarray(image_b), offset @ transform, (canvas_width, canvas_height))
    warped_a = cv2.warpPerspective(np.asarray(image_a), offset, (canvas_width, canvas_height))
    mask_a = cv2.warpPerspective(
        np.ones((height_a, width_a), dtype=np.uint8),
        offset, (canvas_width, canvas_height),
    )
    mask_b = cv2.warpPerspective(
        np.ones((height_b, width_b), dtype=np.uint8),
        offset @ transform, (canvas_width, canvas_height),
    )
    overlap = (mask_a > 0) & (mask_b > 0)
    only_a = (mask_a > 0) & ~overlap
    only_b = (mask_b > 0) & ~overlap
    composite = np.zeros_like(warped_a)
    composite[only_a] = warped_a[only_a]
    composite[only_b] = warped_b[only_b]
    composite[overlap] = (
        warped_a[overlap].astype(np.uint16) + warped_b[overlap].astype(np.uint16)
    ).astype(np.uint8) // 2

    from PIL import Image
    output = BytesIO()
    Image.fromarray(composite).save(output, format="PNG")
    confidence = min(0.99, 0.65 * ratio + 0.35 * min(1.0, inliers / 30))
    return VisualAssociation(
        "reconstructed", confidence, ids,
        "A stable geometric transform aligned overlapping visual features. "
        "Original fragments and provenance must remain attached to this composite.",
        composite_base64=base64.b64encode(output.getvalue()).decode("ascii"),
        evidence=evidence,
        requires_human_review=confidence < 0.90,
    )
