import pytest

from docintel.confidence import assess_ocr_observations
from docintel.models import TextObservation


def observation(confidence):
    return TextObservation(text="recognized", engine="test-engine", confidence=confidence)


def test_missing_confidence_requires_human_review():
    result = assess_ocr_observations([observation(None)])[0]
    assert result.band == "unavailable"
    assert result.requires_human_review


def test_low_and_moderate_engine_scores_require_review():
    results = assess_ocr_observations([observation(0.2), observation(0.7)])
    assert [item.band for item in results] == ["low", "moderate"]
    assert all(item.requires_human_review for item in results)


def test_high_engine_score_is_not_claimed_as_correctness_probability():
    result = assess_ocr_observations([observation(0.97)])[0]
    assert result.band == "high"
    assert not result.requires_human_review
    assert "not a guarantee of correctness" in result.rationale
    assert result.raw_score == 0.97


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"low_threshold": -0.1}, "low_threshold"),
        ({"review_threshold": 1.1}, "review_threshold"),
        ({"low_threshold": 0.9, "review_threshold": 0.8}, "cannot exceed"),
    ],
)
def test_thresholds_are_validated(kwargs, message):
    with pytest.raises(ValueError, match=message):
        assess_ocr_observations([observation(0.5)], **kwargs)


def test_out_of_range_engine_score_requires_review():
    result = assess_ocr_observations([observation(1.2)])[0]
    assert result.band == "unavailable"
    assert result.requires_human_review
