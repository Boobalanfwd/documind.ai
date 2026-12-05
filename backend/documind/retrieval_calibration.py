"""Small offline threshold tuner for labeled retrieval-score examples."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ThresholdMetrics:
    threshold: float
    precision: float
    recall: float
    f1: float


def calibrate_threshold(examples: list[tuple[float, bool]]) -> ThresholdMetrics:
    if not examples:
        raise ValueError("calibration_examples_empty")
    candidates = sorted({score for score, _ in examples})
    options: list[ThresholdMetrics] = []
    for threshold in candidates:
        predicted = [score >= threshold for score, _ in examples]
        true_positive = sum(
            is_relevant and is_predicted
            for (_, is_relevant), is_predicted in zip(examples, predicted, strict=True)
        )
        false_positive = sum(
            not is_relevant and is_predicted
            for (_, is_relevant), is_predicted in zip(examples, predicted, strict=True)
        )
        false_negative = sum(
            is_relevant and not is_predicted
            for (_, is_relevant), is_predicted in zip(examples, predicted, strict=True)
        )
        precision = (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else 0.0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else 0.0
        )
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        options.append(ThresholdMetrics(threshold, precision, recall, f1))
    return max(options, key=lambda item: (item.f1, item.precision, item.threshold))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "evaluation" / "grounding_thresholds.json",
    )
    args = parser.parse_args()
    dataset: dict[str, Any] = json.loads(args.dataset.read_text())
    examples = [(float(row["score"]), bool(row["relevant"])) for row in dataset["examples"]]
    print(
        json.dumps(
            {"dataset": str(args.dataset), **calibrate_threshold(examples).__dict__}, indent=2
        )
    )


if __name__ == "__main__":
    main()
