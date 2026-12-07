# Current classifier snapshot, 2026-12-07

This is a **training-shard diagnostic**, not an independent baseline or candidate improvement. It records the current classifier before changing training or runtime behavior.

## Checkpoint history recovered

The user confirmed they took the older collection's photos, permit training, and have an earlier run at `best.pt`. [Permission evidence](../eight-species-v1/provenance-training-permission.json) applies to the checksum-bound 1,907-image inventory.

The active checkpoint is `runs/classify/crabs-yolov8n-2/weights/best.pt`, SHA-256 `6b99fea4533fd83425ab64780da30f149fbe69c46730b12578a822edbf3a7143`. Its embedded metadata records:

- Eight registered classes in the explicit order saved in [checkpoint metadata](checkpoint-metadata.json).
- Checkpoint date `2026-11-22T21:48:59.950886+08:00`, Ultralytics 8.4.216.
- YOLOv8n classifier, requested 30 epochs, 224 pixels, batch 32, seed 42, GPU 0.
- Original data path `C:\Users\User\Desktop\KuhGungGeng\data\crabs-classification` and run `crabs-yolov8n-2`.
- Historical saved validation top-1 score 0.97101, top-5 1.0. These are checkpoint-reported scores; their examples/split independence were not recovered or verified.

The checkpoint-recorded Desktop checkout is absent. Only the weight file remains in this checkout's run directory. Targeted filename searches under Documents found no original `split.jsonl`, preparation report, run `args.yaml` or `results.csv`. The checkpoint contains training configuration and aggregate metrics, **not per-image split membership**. Do not infer splits from seed 42 or treat the old collection as a new held-out evaluation set. No optimizer resume state is claimed from this inference checkpoint (`epoch=-1`).

## Measured diagnostic

Used all 59 approved object crops from the frozen **training** shard, retaining its split and user-reviewed labels. EXIF-transpose RGB, reviewed xyxy boxes with floor/ceil pixel bounds, native Ultralytics classification preprocessing, 224 pixels, CPU, batch 1, five warmup calls. Detector, verification and image-quality gates were bypassed. The threshold-only decision uses the current classifier's .70 top score / .15 top-two margin.

| Result | Count |
|---|---:|
| Top-1 correct | 44 / 59 (74.6%) |
| Named by score/margin rule | 46 / 59 |
| Correct among named | 38 / 46 (82.6%) |
| Wrong named | 8 / 46 |
| Abstained | 13 / 59 |
| Blue swimming top-1 correct | 20 / 20 |
| Three-spot top-1 correct | 24 / 39 |

All eight wrong named cases were user-labeled three-spot crabs. This supports investigating the classifier's three-spot errors; it does not prove the benefit of any proposed fix. Do not tune thresholds on this shard and call that calibration.

Median classifier-call time 14.22 ms, p95 17.57 ms on this CPU environment (Python 3.12.10, torch 2.15.0+cpu, Ultralytics 8.4.228). This includes the predict call/preprocessing but excludes image loading/cropping, detection, verification, API and browser time. There are only 59 crops, below the 100-frame latency protocol. Do not extrapolate live FPS or fast-motion tracking performance.

Full ordered probability vectors and per-object decisions/times are in [predictions](predictions.jsonl); [summary](summary.json) records model/data/prediction checksums, settings, support and limitations. The source/model hashes stayed unchanged. This single correlated session represents only two species and provides no unknown-species or non-crab rejection measurements.

## Reproduction

Do not repeat the completed snapshot unless affected inputs change. Use a new output version if rerunning.

```powershell
.venv\Scripts\python.exe scripts/capture_classifier_diagnostic.py data/curation/new-photos-frozen-v1/frozen.jsonl 'crab photos' runs/classify/crabs-yolov8n-2/weights/best.pt docs/qa/classifier-diagnostic-v1
```

The capture script rejects non-training splits, checksum changes, unreviewed labels/boxes and malformed vectors. It does not train, change models or evaluate sealed data. Artifact checks verified all 59 vectors, recalculated counts/threshold decisions and checked model/manifest/prediction fingerprints. Independent development evaluation and tracking measurements remain pending.
