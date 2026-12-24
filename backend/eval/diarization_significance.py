"""Is one diarization model reliably better than another on the same clips?

Reads the committed per-clip results, so it needs no models, audio or token:

    uv run python eval/diarization_significance.py
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path


def paired_differences(rows: list[dict], first: str, second: str, metric: str) -> list[float]:
    """Error of ``second`` minus error of ``first`` per clip. Positive favours ``first``."""
    scores: dict[str, dict[int, float]] = {first: {}, second: {}}
    for row in rows:
        if row["model_id"] in scores and metric in row:
            scores[row["model_id"]][row["clip_index"]] = row[metric]
    shared = sorted(scores[first].keys() & scores[second].keys())
    return [scores[second][clip] - scores[first][clip] for clip in shared]


def bootstrap_interval(values: list[float], rounds: int = 10_000) -> tuple[float, float]:
    rng = random.Random(0)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(rounds))
    return means[int(rounds * 0.025)], means[int(rounds * 0.975) - 1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=Path(__file__).with_name("diarization_results.json"))
    parser.add_argument("--first", default="pyannote/speaker-diarization-community-1")
    parser.add_argument("--second", default="pyannote/speaker-diarization-3.1")
    args = parser.parse_args()

    rows = json.loads(args.results.read_text(encoding="utf-8"))["per_clip"]
    for metric in ("der", "jer"):
        values = paired_differences(rows, args.first, args.second, metric)
        low, high = bootstrap_interval(values)
        verdict = "excludes 0" if low > 0 or high < 0 else "includes 0"
        print(
            f"{metric.upper()}: {args.first} is better by {sum(values) / len(values):+.4f} "
            f"over {len(values)} clips, 95% CI [{low:+.4f}, {high:+.4f}] ({verdict}), "
            f"ahead on {sum(value > 0 for value in values)} clips"
        )


if __name__ == "__main__":
    main()
