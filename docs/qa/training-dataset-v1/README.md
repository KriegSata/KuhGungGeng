# Reviewed dataset preparation

Current action: [experimental GPU retraining](../retraining-v1/README.md) has been launched. The missing six-species evaluation groups limit accuracy claims and promotion; they do not prevent experimental training. Read the live run status before launching any further job.

Current dataset: `data/curation/crab-training-frozen-v2/`. Current exports: `data/curation/crab-training-export-v2/`. Current classifier baseline: `data/curation/crab-validation-baseline-v2/`. The v1 outputs are superseded drafts; use v2. Original photos, human annotations, earlier frozen assignments and models remain intact.

The admission pass keeps 5,282 expanded-collection photos and the existing 59-photo training shard: **5,341 photos / 5,747 reviewed objects**. All eight species appear in training. The original 59 photos remain training-only in their confirmed single session.

| Expanded-collection decision | Photos |
|---|---:|
| Admitted | 5,282 |
| Suitability/completeness holds | 119 |
| User exclusions | 1,067 |
| Deferred copies, unreviewed | 1,146 |
| Total representatives | 7,614 |

The 119 holds comprise 102 cases in the main queues plus 17 additional object-level flags found during admission. Parts, shells, photo-of-photo, possible artificial subjects, extreme closeups and incomplete crowds are omitted from this first dataset. Their original user-approved labels/geometry remain intact. This is a conservative training policy, not a new human rejection or a detector-negative label. [Held-photo index](held-photo-index.csv).

Grouping uses every representative, including excluded/deferred bridging photos, all three saved duplicate registries, observation/observer/creator records, source photo IDs, exact/canonical hashes and conservative radius-4 perceptual-hash links. Cached identities are reused after source-byte checks; no detection, collection-wide decoding or duplicate proposal jobs were repeated. Perceptual candidates only constrain splits; they do not remove images or inherit approval. Missing capture sessions stay null. Unknown pools and known historical exposure remain training-only.

| Partition | Photos | Objects | Admitted connected groups |
|---|---:|---:|---:|
| Train | 4,939 | 5,312 | 210 |
| Validation | 118 | 124 | 56 |
| Calibration | 138 | 153 | 41 |
| Test | 146 | 158 | 61 |

Source-group holdouts cover **Asian shore and three-spot swimming crabs only**. The other six species lack documented independent capture/source groups. The user confirmed that neither additional records nor fresh independent media is available yet. No arbitrary within-folder random split or invented session was used. Seed 42 and connected-group assignments are frozen; no rerolling after seeing predictions.

Exports contain 5,057 train/validation images with single-class `0: crab` YOLO labels and 5,436 reviewed species crops. Detector images retain aspect ratio with maximum side 1,280; normalized center-xywh labels refer to the same full image. Classifier crops use EXIF-oriented RGB, reviewed floor/ceil bounds and aspect-preserving padding to 256 square pixels. All source attributions, licenses, aliases and permission evidence remain in the manifests. Previously generated files were reused only after matching source, split, species, geometry and artifact checksums. Calibration/test pixels were not exported or used for inference.

## Measured baseline and limits

On the RTX 5060, the unchanged current classifier produced **103/124 correct top-1 labels** across 118 validation photos. The existing 0.70 top-score / 0.15 margin rule named 109 objects, including **14 wrong labels**; 15 abstained. This measures the classifier on reviewed native crops of two species. It bypasses detection, quality verification, tracking and the API. It is not eight-species accuracy or an end-to-end speed comparison. Full probability vectors and confusion matrices are saved; thresholds were not tuned. [Baseline report](classifier-baseline.json).

The model's historical per-image membership is unavailable. Known exact, near-hash, source and creator overlaps were restricted to training, but complete independence cannot be proved. Calibration/test data remains unused. No candidate was trained or promoted.

## Remaining requirements

Before eight-species candidate selection and the planned release evaluation, obtain independent groups for the other six species. Reviewed detector negatives, unknown crab species and identity-annotated motion videos also remain absent from the admitted dataset. Older QA source manifests were used as exposure guards, not silently promoted into reviewed negatives.

The initial export omitted a runnable configuration. A separate experimental run now supplies isolated training views and configurations while preserving this dataset. Full evaluation/release gates remain open. Do not regenerate reviewed PDFs or rerun completed proposal/inventory jobs.

## Artifacts and reproduction

- [Readiness snapshot](readiness.json), [artifact verification](verification.json), [export summary](export-summary.json).
- Frozen `frozen.jsonl`, `leakage-groups.json`, `admission-decisions.jsonl`, `class-map.json` under `data/curation/crab-training-frozen-v2/`.
- Export `detection-manifest.jsonl`, `crop-manifest.jsonl`, `verified-source-checksums.jsonl` under `data/curation/crab-training-export-v2/`.
- Baseline `summary.json` and full vectors in `predictions.jsonl` under `data/curation/crab-validation-baseline-v2/`.
- Tools: `python -m ml.prepare_reviewed_training --help`, `python -m ml.evaluate_reviewed_validation --help`. Existing output paths reject overwrites; choose new versions only if inputs or policy change.

Focused tests cover omitted/deferred images, geometry/count/suitability gates including object-level flags, conservative grouping through nonadmitted copies, historical exposure, CC0 observer identities, existing training anchors, sealed export isolation, changed-source failures, checked artifact reuse and probability/metric validation. They do not establish recognition accuracy or tracking performance.
