# Evaluation

| Script | Question | Needs |
|---|---|---|
| `retrieval_eval.py` | Does Q&A retrieve the passages a human would? | Network, CPU |
| `diarization_eval.py` | Which diarization model makes the fewest errors? | GPU, HF token |
| `diarization_significance.py` | Is that difference reliable? | Nothing |
| `insights_eval.py` | Are objections and action items found? | Nothing, or HF token for `--backend llm` |

## Retrieval

`retrieval_eval.py` scores the app's own chunking and ranking code on [QMSum](https://github.com/Yale-LILY/QMSum), where annotators marked the transcript turns that answer each question. QMSum covers product, academic and committee meetings. No public sales-call set has comparable labels, so read these as transcript retrieval numbers.

The design was chosen on the validation split. The test split was then run once with it (244 questions, 2,535 chunks, `k=5`):

| Retriever | Hit@5 | MRR | Precision@5 | Turn recall |
|---|---:|---:|---:|---:|
| Embeddings only (previous version) | 0.844 | 0.620 | 0.334 | 0.366 |
| BM25 only | 0.816 | 0.603 | 0.331 | 0.373 |
| Hybrid | 0.865 | 0.649 | 0.360 | **0.397** |
| **Hybrid + speaker labels (app)** | **0.881** | **0.670** | **0.383** | 0.390 |

Paired bootstrap over questions, app minus embeddings only, 95% interval: MRR +0.005 to +0.098, precision +0.024 to +0.074, hit rate -0.008 to +0.082, turn recall -0.013 to +0.062. MRR and precision improve reliably. The hit-rate and recall gains could still be noise.

Overlapping chunks by 200 characters scored slightly higher on validation (MRR 0.653 vs 0.628). It was left out to keep each quote in a single chunk, and it is the next thing to test.

Full output: `retrieval_results.json`. Reproduce it with `python eval/retrieval_eval.py --split test`.

## Insights

`insights_eval.py` compares objection and action-item detection with four short calls in `data/labelled_calls.json`. They are synthetic, written and labelled by hand for this repository, so this is a regression check and not a quality claim. The offline keyword rules find only 3 of the 6 labelled objections, all correctly. They miss the ones phrased without a keyword, which is why the LLM is the primary path.

## Diarization


Offline benchmark runner for comparing baseline pyannote diarization pipelines and Callhome fine-tuned models on timestamp-labeled two-speaker clips.

By default it loads `talkbank/callhome` with config `"eng"`.

### Models included by default

- `pyannote/speaker-diarization-community-1`
- `pyannote/speaker-diarization-3.1`
- `mhdp-africa/speaker-segmentation-fine-tuned-callhome`

### Setup

```bash
cd backend
uv sync --group dev
```

Set your Hugging Face token (required for gated dataset/models):

```bash
# PowerShell
$env:HF_TOKEN="hf_xxx"
```

### Quick run

```bash
cd backend
uv run --no-sync python eval/diarization_eval.py --max-samples 20
```

### Full run

```bash
cd backend
uv run --no-sync python eval/diarization_eval.py --split data
```

For CALLHOME specifically, prefer:

```bash
cd backend
uv run --no-sync python eval/diarization_eval.py --split data
```

### Custom run options

Evaluate only selected models:

```bash
uv run --no-sync python eval/diarization_eval.py `
  --model pyannote/speaker-diarization-community-1 `
  --model pyannote/speaker-diarization-3.1 `
  --model pyannote/speaker-diarization-3.0 `
  --dataset-config eng `
  --max-samples 50
```

Override dataset columns if needed:

```bash
uv run --no-sync python eval/diarization_eval.py `
  --audio-column audio `
  --timestamps-column timestamps_start `
  --timestamps-end-column timestamps_end `
  --speakers-column speakers
```

### Outputs

- `eval/diarization_results.csv`: aggregate per-model metrics
- `eval/diarization_results.json`: aggregate + per-clip details/errors

Metrics:

- `DER`: diarization error rate
- `JER`: jaccard error rate
- `avg_infer_seconds`: average inference time per clip

### Benchmark snapshot (2026-04-08)

Command used:

```bash
uv run -m eval.diarization_eval --split data --max-samples 35 \
  --model pyannote/speaker-diarization-community-1 \
  --model pyannote/speaker-diarization-3.1 \
  --model mhdp-africa/speaker-segmentation-fine-tuned-callhome
```

Results:

| Model | Clips | DER | JER | Avg sec/clip | Notes |
|---|---:|---:|---:|---:|---|
| `pyannote/speaker-diarization-community-1` | 35 | 0.1971 | 0.2808 | 41.73 | Best DER/JER in this run |
| `pyannote/speaker-diarization-3.1` | 35 | 0.2079 | 0.2948 | 35.87 | Faster but lower accuracy |
| `mhdp-africa/speaker-segmentation-fine-tuned-callhome` | 35 | 0.2079 | 0.2948 | 35.90 | Similar to 3.1 in this run |

Current default recommendation for SalesLens diarization: `pyannote/speaker-diarization-community-1`.

### How sure is that ranking?

`diarization_significance.py` pairs the committed per-clip scores. `community-1` beats `3.1` by 0.0108 DER (95% interval -0.0017 to +0.0310) and 0.0141 JER (-0.0021 to +0.0418). It is ahead on 18 of 35 clips by DER. Both intervals include zero, so `community-1` is the better estimate, but 35 clips do not prove it. A larger `--max-samples` would settle it.

Two more notes on the snapshot. The committed result files record 41.40, 35.53 and 35.58 seconds per clip. The Callhome fine-tuned entry loaded as a full pipeline and matches `3.1` exactly on every clip, so it says nothing about the fine-tuned segmentation weights.
