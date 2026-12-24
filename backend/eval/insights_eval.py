"""Score objection and action-item detection against labelled calls.

The four calls in eval/data are synthetic and small, so this is a regression
check that compares backends. It is not a claim about real calls.

    uv run python eval/insights_eval.py                  # keyword rules, offline
    uv run python eval/insights_eval.py --backend llm    # needs HF_TOKEN
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.services.intelligence import detect_objections, extract_actions, llm_intelligence

DATA = Path(__file__).parent / "data" / "labelled_calls.json"


def analyse(segments: list[dict], backend: str) -> dict[str, list[dict]]:
    if backend == "rules":
        return {
            "objection": detect_objections(segments),
            "action_item": extract_actions(segments),
        }
    result = llm_intelligence(segments)
    if not result:
        raise SystemExit("The LLM gave no usable analysis. Check HF_TOKEN and the log above.")
    return {"objection": result["objections"], "action_item": result["action_items"]}


def evaluate(calls: list[dict], backend: str) -> dict[str, dict[str, float]]:
    counts = {label: {"tp": 0, "fp": 0, "fn": 0, "ungrounded": 0} for label in ("objection", "action_item")}
    for call in calls:
        segments = [{k: v for k, v in s.items() if k != "label"} for s in call["segments"]]
        found = analyse(segments, backend)
        for label, tally in counts.items():
            expected = {s["start_time"] for s in call["segments"] if s["label"] == label}
            predicted = {item["timestamp"] for item in found[label] if item["grounded"]}
            tally["tp"] += len(expected & predicted)
            tally["fp"] += len(predicted - expected)
            tally["fn"] += len(expected - predicted)
            tally["ungrounded"] += sum(not item["grounded"] for item in found[label])

    report = {}
    for label, tally in counts.items():
        predicted = tally["tp"] + tally["fp"] + tally["ungrounded"]
        actual = tally["tp"] + tally["fn"]
        precision = tally["tp"] / predicted if predicted else 0.0
        recall = tally["tp"] / actual if actual else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        report[label] = {"precision": precision, "recall": recall, "f1": f1, "ungrounded": tally["ungrounded"], "support": actual}
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", choices=("rules", "llm"), default="rules")
    args = parser.parse_args()
    calls = json.loads(DATA.read_text(encoding="utf-8"))["calls"]
    print("| Label | Precision | Recall | F1 | Ungrounded | Support |\n|---|---:|---:|---:|---:|---:|")
    for label, row in evaluate(calls, args.backend).items():
        print(f"| {label} | {row['precision']:.2f} | {row['recall']:.2f} | {row['f1']:.2f} | {row['ungrounded']} | {row['support']} |")


if __name__ == "__main__":
    main()
