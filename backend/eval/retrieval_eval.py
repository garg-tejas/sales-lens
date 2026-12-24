"""Measure transcript retrieval on QMSum, a public meeting question-answering set.

QMSum (Zhong et al., NAACL 2021, MIT licence) pairs questions with the transcript
turns that human annotators marked as relevant, so retrieval can be scored
without an LLM or a Hugging Face token. The data is downloaded at a pinned
commit and is not stored in this repository.

    uv run python eval/retrieval_eval.py --split test
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

import numpy as np

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.services.rag import TOP_K, embed_texts
from app.services.retrieval import bm25_ranking, reciprocal_rank_fusion
from app.services.transcript_evidence import chunk_segments

COMMIT = "83d7768c1f2b4dfeb091385d3dc7e239b8e5bb7e"
URL = "https://raw.githubusercontent.com/Yale-LILY/QMSum/{commit}/data/ALL/jsonl/{split}.jsonl"
SEGMENT_CHARS = 300  # roughly one Whisper segment
METRICS = ("hit", "mrr", "precision", "turn_recall")
BASELINE = "dense"
APP = "hybrid + speakers"


def load_meetings(split: str, cache_dir: Path) -> list[dict]:
    path = cache_dir / f"qmsum-{COMMIT[:8]}-{split}.jsonl"
    if not path.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(URL.format(commit=COMMIT, split=split)) as response:
            path.write_bytes(response.read())
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def to_segments(meeting: dict, with_speakers: bool) -> list[dict]:
    """Split turns into Whisper-sized segments. The turn number stands in for time."""
    segments = []
    for turn, entry in enumerate(meeting["meeting_transcripts"]):
        text = " ".join(re.sub(r"\{\w+\}", " ", entry["content"]).split())
        pieces: list[str] = []
        for sentence in re.split(r"(?<=[.?!])\s+", text):
            if pieces and len(pieces[-1]) + len(sentence) < SEGMENT_CHARS:
                pieces[-1] += " " + sentence
            else:
                pieces.append(sentence)
        for piece in pieces:
            segments.append(
                {
                    "speaker": entry["speaker"] if with_speakers else "",
                    "text": piece,
                    "start_time": turn,
                    "end_time": turn,
                }
            )
    return segments


def score(ranking: list[int], chunk_turns: list[set[int]], gold: set[int], k: int) -> list[float]:
    relevant = [bool(chunk_turns[index] & gold) for index in ranking[:k]]
    found = set().union(*(chunk_turns[index] for index in ranking[:k]))
    first = next((rank for rank, hit in enumerate(relevant, start=1) if hit), None)
    return [
        float(any(relevant)),
        1 / first if first else 0.0,
        sum(relevant) / k,
        len(found & gold) / len(gold),
    ]


def evaluate(meetings: list[dict], chunk_size: int, k: int) -> tuple[dict[str, np.ndarray], int]:
    results: dict[str, list[list[float]]] = {}
    chunk_total = 0
    for number, meeting in enumerate(meetings, start=1):
        queries = meeting["specific_query_list"]
        if not queries:
            continue
        questions = [query["query"] for query in queries]
        question_vectors = embed_texts(questions)
        for with_speakers in (False, True):
            chunks = chunk_segments(to_segments(meeting, with_speakers), chunk_size)
            chunk_total += len(chunks) if with_speakers else 0
            texts = [chunk["text"] for chunk in chunks]
            turns = [{int(span["start_time"]) for span in chunk["spans"]} for chunk in chunks]
            similarity = question_vectors @ embed_texts(texts).T
            suffix = " + speakers" if with_speakers else ""
            for query, question, scores in zip(queries, questions, similarity, strict=True):
                gold = {
                    turn
                    for start, end in query["relevant_text_span"]
                    for turn in range(int(start), int(end) + 1)
                }
                dense = np.argsort(-scores, kind="stable").tolist()
                lexical = bm25_ranking(question, texts)
                for name, ranking in (
                    ("dense", dense),
                    ("bm25", lexical),
                    ("hybrid", reciprocal_rank_fusion([dense, lexical])),
                ):
                    results.setdefault(name + suffix, []).append(score(ranking, turns, gold, k))
        print(f"  {number}/{len(meetings)} meetings", file=sys.stderr, flush=True)
    return {name: np.array(rows) for name, rows in results.items()}, chunk_total


def paired_interval(difference: np.ndarray, rounds: int = 10_000) -> tuple[float, float]:
    """95% bootstrap interval for the mean of paired per-question differences."""
    rng = np.random.default_rng(0)
    samples = rng.choice(difference, size=(rounds, len(difference))).mean(axis=1)
    low, high = np.percentile(samples, [2.5, 97.5])
    return float(low), float(high)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=("val", "test"), default="test")
    parser.add_argument("--chunk-size", type=int, default=settings.transcript_chunk_size)
    parser.add_argument("--k", type=int, default=TOP_K)
    parser.add_argument("--cache-dir", type=Path, default=Path("eval/.cache"))
    parser.add_argument("--output", type=Path, help="write the results as JSON")
    args = parser.parse_args()

    results, chunk_total = evaluate(
        load_meetings(args.split, args.cache_dir), args.chunk_size, args.k
    )
    questions = len(results[BASELINE])
    report = {
        "dataset": f"QMSum {args.split} @ {COMMIT[:8]}",
        "questions": questions,
        "chunks": chunk_total,
        "chunk_size": args.chunk_size,
        "k": args.k,
        "embedding_model": settings.embedding_model,
        "results": {
            name: dict(zip(METRICS, (round(float(v), 4) for v in rows.mean(axis=0)), strict=True))
            for name, rows in results.items()
        },
        "app_minus_baseline_95ci": {
            metric: [round(v, 4) for v in paired_interval(results[APP][:, i] - results[BASELINE][:, i])]
            for i, metric in enumerate(METRICS)
        },
    }

    print(f"{report['dataset']}: {questions} questions, {chunk_total} chunks, k={args.k}\n")
    print("| Retriever | " + " | ".join(METRICS) + " |\n|---|" + "---:|" * len(METRICS))
    for name, values in report["results"].items():
        print(f"| {name} | " + " | ".join(f"{values[m]:.3f}" for m in METRICS) + " |")
    print(f"\n95% interval, {APP} minus {BASELINE}:")
    for metric, (low, high) in report["app_minus_baseline_95ci"].items():
        print(f"  {metric}: {low:+.3f} to {high:+.3f}")
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
