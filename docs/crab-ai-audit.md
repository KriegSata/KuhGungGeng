# Milestone 1: implementation audit

Observed 2026-12-06. This is a source/environment audit, not a model accuracy benchmark.

## Runtime findings

| Component | Present behavior | Work still required |
|---|---|---|
| `backend/crab_guard.py` | YOLOE proposal pass at 640, retry at 960 if empty; up to five crops, each redetected at >=0.60 | Low-confidence recovery must precede display verification; expensive crop redetection must be timed, not silently removed |
| `crab-annotator/config.json` | Bundled proposal cutoff 0.26; custom detector default in Settings is 0.35 | Neither path supplies boxes down to ByteTrack's 0.10 recovery threshold |
| `backend/classifier.py` | Serial 224px CPU crop classification inside detector-owned `predict`; top-1 >=0.70 and margin >=0.15, then discard rejected probability vectors | Raw vector/logit adapter, batching, scheduler, calibrated rejection, EMA |
| `backend/main.py` | `/live-identification` runs full photo inspection before tracking; returns approved boxes, names and track IDs; ambiguous boxes require optional independent verifier | Track first, then classify eligible crops; define verified crab/unknown-species distinction |
| `backend/live_tracking.py` | Per-owner/stream state, 128-entry bound, 30s idle TTL; high/new=.5, low=.1, buffer=3 updates, match=.9, no score fusion | Configurable thresholds, timestamps, elapsed-time expiry; strict stream/frame identity and bounded history |
| `frontend/liveIdentification.ts` | Sequential checks no faster than 250ms; sharper-frame retry; five-second top-1 agreement history; reset stream on clear/error | Server-owned probability decisions; frame/model generations; no duplicate confirmation in browser |
| Model display | Same label on three checks; history can survive a short miss | This is not averaging probabilities and is not calibrated unknown-species rejection |

The browser samples three frames over roughly 100ms to select a sharper frame. Request inference and network latency remain additional costs. A 250ms timer does not establish 4 processed FPS.

The tracker falls back to confidence 1.0 when upstream results have no detector score. The planned adapter must require explicit, validated detector confidence. A missing score cannot authorize a new track.

The current API permits an omitted stream ID (zero UUID), so older clients within the same owner can share that state. New live schema must require stream ID, sequence and generation while defining legacy behavior explicitly.

## Training/data findings

- `ml/train_classification.py` uses folder labels as provisional hints, exact-hash deduplication, connected dHash groups (distance <=4), and train/val/test. It saves normalized checksums and calls `ml.validate_classification.audit` before training.
- `ml/validate_classification.py` checks checksums, file inventory, leakage, all-class coverage, and confusion-matrix metrics. Its explicit `--model` command evaluates sealed test data; do not use this repeatedly for candidate selection.
- `ml/split.py` requires reviewed provenance, groups observation/creator/hash/near-duplicates, and emits train/validation/calibration/test. Existing folder preparation has no calibration split: a versioned adapter is needed, not an implicit rename or resplit.
- `ml/train_yolov8.py` currently requires at least two species classes and one box per row. It is not the proposed single-class, multi-crab, negative-image training path. Its normalized top-left box coordinates also need conversion to YOLO center coordinates; repeated rows can overwrite labels. Address this in the new versioned training exporter, not by treating it as ready.
- Current checkout has only three files under `data` and one classifier checkpoint under `runs`; no prepared classification split was found. Old dataset comparisons therefore cannot be claimed exhaustive.
- Source metadata exists under `docs/qa/manifests`. Earlier QA reports are development/regression evidence, not a fresh sealed release benchmark. No labeled tracking video benchmark was established by this audit.
- Existing model assets include YOLOE checkpoints/prompts, the bundled species classifier, and experimental verifier/detector files. Preserve them.

## Environment

| Environment | Observed packages/hardware |
|---|---|
| App `.venv` | Python 3.12.10; torch 2.15.0 CPU build, torchvision 0.29.2; Ultralytics 8.4.228; ORT 1.32.0; NumPy 2.5.4; lap 0.5.14; pytest 9.1.1 |
| Training `.venv-training` | Python 3.12.10; torch 2.7.1+cu128; torchvision 0.22.1+cu128; Ultralytics 8.4.227; CUDA available; NVIDIA RTX 5060, 7.96 GiB VRAM |
| Frontend | Node executable at `C:/Program Files/nodejs/node.exe`, observed v26.14.0 |

CUDA availability was queried; no dataset training or CUDA backward check was run. The app environment currently cannot gain GPU speed simply by selecting `device=0`. Isolate runtime conversion/parity checks by environment and record which interpreter runs each benchmark.

## Baseline code checks

- `.venv/Scripts/python.exe -m pytest -p no:cacheprovider --tb=short`: **64 passed**, 21 deprecation warnings (FastAPI/httpx and Pillow). No real-world accuracy claim follows.
- Frontend baseline: **50 passed, 4 failed out of 54**, recorded in `.cache/milestone-audit-frontend.json`; failure names are in the latest session handoff. Existing UI failures are outside the runtime/data-tool changes in this session.
- No runtime model or threshold was changed by this audit. Uncommitted user changes to README, training/setup scripts, training lock, validation module/tests and editor settings are preserved.

## Implementation checklist

1. Define model, annotation and tracking contracts before adapters.
2. Inventory new photos and compare to available historical metadata without assigning trusted labels.
3. Stage image-review tasks and draft boxes; retain explicit pending review and provenance fields.
4. Obtain reviewed boxes/species/negatives and labeled videos before data-dependent acceptance claims.
5. Add versioned single-class multi-object/negative training export and calibration splits.
6. Implement track-first scheduling, full-vector EMA and Unsure; replace frontend top-1 voting only when the new server contract is ready.
7. Tune and benchmark the selected runtime; retain unknown crab boxes separately from species acceptance.
