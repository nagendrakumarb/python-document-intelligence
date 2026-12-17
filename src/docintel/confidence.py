"""Conservative interpretation of raw OCR confidence scores.

Engine confidence values are not assumed to be calibrated probabilities.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from docintel.models import TextObservation


ConfidenceBand = Literal["unavailable", "low", "moderate", "high"]


@dataclass(frozen=True, slots=True)
class OCRConfidenceAssessment:
    """A transparent heuristic assessment of one OCR observation."""

    observation_index: int
    engine: str
    raw_score: float | None
    band: ConfidenceBand
    requires_human_review: bool
    rationale: str


def assess_ocr_observations(
    observations: tuple[TextObservation, ...] | list[TextObservation],
    *,
    review_threshold: float = 0.85,
    low_threshold: float = 0.50,
) -> tuple[OCRConfidenceAssessment, ...]:
    """Flag OCR observations for review without treating scores as probabilities.

    The bands describe only the engine-reported score. They do not estimate
    the probability that recognized text is correct.
    """
    if not 0.0 <= low_threshold <= 1.0:
        raise ValueError("low_threshold must be between 0 and 1.")
    if not 0.0 <= review_threshold <= 1.0:
        raise ValueError("review_threshold must be between 0 and 1.")
    if low_threshold > review_threshold:
        raise ValueError("low_threshold cannot exceed review_threshold.")

    assessments: list[OCRConfidenceAssessment] = []
    for index, observation in enumerate(observations):
        score = observation.confidence
        if score is None:
            band: ConfidenceBand = "unavailable"
            review = True
            rationale = "The OCR engine supplied no confidence score."
        elif not 0.0 <= score <= 1.0:
            band = "unavailable"
            review = True
            rationale = "The OCR confidence score is outside the expected range."
        elif score < low_threshold:
            band = "low"
            review = True
            rationale = "The engine-reported score is below the low-score threshold."
        elif score < review_threshold:
            band = "moderate"
            review = True
            rationale = "The engine-reported score is below the review threshold."
        else:
            band = "high"
            review = False
            rationale = (
                "The engine-reported score meets the configured threshold; "
                "this is not a guarantee of correctness."
            )

        assessments.append(
            OCRConfidenceAssessment(
                observation_index=index,
                engine=observation.engine,
                raw_score=score,
                band=band,
                requires_human_review=review,
                rationale=rationale,
            )
        )
    return tuple(assessments)
