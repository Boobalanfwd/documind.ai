import pytest

from documind.retrieval_calibration import calibrate_threshold


def test_calibration_chooses_a_threshold_that_separates_relevant_candidates():
    result = calibrate_threshold([(0.91, True), (0.84, True), (0.67, False), (0.42, False)])
    assert result.threshold == 0.84
    assert result.precision == 1.0
    assert result.recall == 1.0
    assert result.f1 == 1.0


def test_calibration_requires_labeled_examples():
    with pytest.raises(ValueError, match="calibration_examples_empty"):
        calibrate_threshold([])
