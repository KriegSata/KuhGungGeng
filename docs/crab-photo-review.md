# New-photo review workflow

Current training preparation: [v2 dataset and resume](qa/training-dataset-v1/README.md). 5,341 admitted photos including59 originals;119 held for suitability/completeness. Issued box/species review complete. Grouped holdouts support two species only;user has no further independent media/group records yet. No new review packet or training run is pending approval.

Current human progress: **5,401 fully box/species-approved photos / 5,816 boxes; 1,067 exclusions. The issued box/species review queue is complete.** Final species-only reply excludes EXP-05217 and EXP-05517 and confirms all seven individuals in EXP-05230 (A-C) and EXP-05279 (A-D) as three-spot swimming crab (`portunus-sanguinolentus`). Geometry is unchanged. All main, correction and species-only sessions are feedback_applied; no box/species cases or ID clarifications remain. Current revision `full-box-review-v1/review-feedback-v28/`; candidate 6,547 photos / 6,918 boxes / 105 missing cases, including unreviewed deferred copies. All 1,146 deferred repeats inherit no approval. Suitability, crowded-instance completeness and related-image grouping remain admission dependencies. No dataset training, model or frozen-split changes.

Historical final main packet: the 364-photo PDF has been reviewed and its feedback applied. All issued main and correction packets are closed. Use current-review-state.json and the status above; older PDFs and generation counts below are archival.

The original 59-photo review and the issued expanded-collection box/species review are complete. Admission checks and independent evaluation remain. No CVAT server task or FiftyOne database has been created; the current models and originals are unchanged.

## Current review: expanded eight-species collection

Historical automatic proposal pass (superseded by the current human-reviewed revision above): The complete automatic box pass is now compiled in `data/curation/expanded-eight-species-v1/full-box-review-v1/index.html`: **7,614 unique images processed**, 6,598 with draft boxes and 1,016 missing-box cases requiring manual annotation/presence review. It links 67 species PDFs and nine missing-case PDFs. [Full guide](qa/expanded-eight-species-v1/full-box-review.md), [verified summary](qa/expanded-eight-species-v1/full-box-review-summary.json). No new training or expanded-set box/species approval has occurred.

Human verification started with `full-box-review-v1/start-here-12.pdf`, EXP-00001–EXP-00012. User reported `4 only 1 specie 2 boxes,`: EXP-00004 is one crab with duplicate boxes. Its superseding single-box proposal is `full-box-review-v1/review-corrections-v1/EXP-00004-corrected.pdf`; native/preview COCO candidates are in the same directory. The user subsequently replied "Box is correct": the revised extent was approved, followed by explicit box/species approval for all first 12. Event `bulk-box-approval-EXP-00004-v1` and approved-box COCO/record copies are in `review-corrections-v1/box-approved-v1/`; the human-review CSV records this one box approval. This reply does not approve the other 11 photos. Original starter/PDF records remain preserved. Use EXP IDs for full-collection replies; they differ from the old packet's numbers.

The user's `C:\Users\User\Documents\new crab picture` folder now contains 8,096 valid images, or 7,614 unique decoded representatives. Authorship/training permission for this expanded set is recorded; do not ask again. Original source credits/licenses are retained where available.

Earlier 96-image review PDFs: `data/curation/expanded-eight-species-v1/box-revisions-v2/corrections-only-23.pdf` (4 pages of changed images) and `corrected-review-96.pdf` in the same directory (16 pages, 12 examples per species). These 116 pending proposals were reused in the full collection, with EXP-00004's later correction preserved separately. The earlier approved 1-59 photos are a separate dataset.

User reports are saved in [first feedback](qa/expanded-eight-species-v1/box-feedback-01.json) and [additional #64 feedback](qa/expanded-eight-species-v1/box-feedback-02.json). #64 is already included in the revision. #9's human-shadow box and #33's clothing box were replaced. #32 shows one crab; #74/#90 need crowded-instance checks. #7 is a phone-screen image; #35/#65/#70 show shell/remains and need training-use decisions. No species or revised box approval is inferred.

See the [expanded review guide](qa/expanded-eight-species-v1/README.md) for the number/species table, missing/multiple-box list, stable EXP IDs, source mappings, review CSVs and checksums. Human review must distinguish species confirmation, crab presence and corrected box extents. The first packet does not approve the remaining collection. No new training or independent accuracy claim has been made.

## Prepared local packet

Directory: `data/curation/new-photos-v1/` (ignored by Git, preserved locally).

| File | Use |
|---|---|
| `images.zip` | 59 unique, EXIF-transposed PNGs, approximately 230 MB; upload as CVAT image-task data |
| `images/` | Same display-oriented images for local inspection |
| `draft-annotations.zip` | COCO-format import of 54 unreviewed detector boxes |
| `draft-coco.json` | Readable form of those draft boxes |
| `cvat-labels.json` | Crab class and nullable/unknown species-review attributes |
| `image-mapping.jsonl` | Source checksums, displayed dimensions, prepared checksums and duplicate aliases |
| `review.csv` | Image-level review, crab presence, reviewer and provenance fields; all pending |
| `packet-summary.json` | Source inventory/model/prompt identities and staging status |

Reproduction (use a new output directory for another run):

```powershell
.venv-training\Scripts\python.exe -m ml.prepare_review docs/qa/new-photos-v1 data/curation/new-photos-v1 --draft-boxes
```

This uses the existing YOLOE checkpoint/prompts on GPU. It produces raw draft proposals, not verified API predictions or a species-accuracy baseline. Detector misses and false boxes are expected. No inference result is treated as a reviewed label.

## Review directly in chat

All 10 species batches are complete: 59 unique photos, 20 user-labeled blue swimming crab (`portunus-pelagicus`) and 39 three-spot swimming crab (`portunus-sanguinolentus`). `chat-review/review-events.jsonl` preserves raw replies; `user-labels.jsonl` stores canonical labels. Species names need not be requested again.

The user confirmed one capture session for all photos and that they took the photos and allow Shellfie training. These are recorded in `session.json`, working CSV/COCO and `grouping-constraints.json`. No expert role, capture date or redistribution permission was inferred. All 60 original paths (including the duplicate alias) must stay in one split.

### Box review complete; dataset frozen

On 2026-12-07 the user explicitly selected **All 59 boxes in the PDF**. Event `box-approval-all59-v1` binds approval to revision v1's annotation checksum. No further species, box or ownership confirmation is needed for this version.

Approved COCO/CSV/event: `data/curation/new-photos-v1/box-revisions-v1/approved-v1/`. Imported collection: `data/curation/new-photos-reviewed-v1/`. Frozen training shard: `data/curation/new-photos-frozen-v1/`. Species labels remain `user_reviewed`, not expert-promoted. `box-review-session.json` records all 59 approvals; original detector/visual drafts remain intact.

All 59 images are in the same training split. The detector export `data/curation/new-photos-detector-v1/` contains 59 images/labels for class `crab`; no training config is emitted without independent validation. See [dataset readiness](qa/new-photos-v1/dataset-readiness.md) for commands, hashes, tests and actual remaining data gaps.

These are the 60 source files (59 unique photos) from workspace `crab photos/`. They are included in the prepared training data, but **no new training run has used them yet**. Existing `best.pt` remains unchanged.

The remaining dependency is independent validation/calibration/test data and tracking videos, not further review of these same photos. Optional CVAT/FiftyOne workflows below remain available for future data; no service upload occurred.

## CVAT review

1. Create an image task on your selected local/private CVAT instance. Use the label definition in `cvat-labels.json` and upload `images.zip`. No images have been uploaded by these scripts.
2. Import `draft-annotations.zip` as COCO annotations. Inspect filename/dimension matching. Check every image, including images without draft boxes.
3. Delete non-crab boxes, add missed crabs, and adjust boxes to include visible shell, legs and claws. Keep separate boxes for separate crabs; do not guess hidden anatomy.
4. Leave `species_id=unknown` unless supported by review. A box around an untrained crab is still a valid crab detection. Set `species_review_status=expert_reviewed` only after an appropriate expert has confirmed that object; uncertain/unreviewed suggestions do not become classifier labels.
5. In a working copy of `review.csv`, set `review_status=reviewed`, reviewer and `crab_presence=true/false` only after reviewing the entire image. A false value requires no crab boxes. Record source, creator, license and training-rights evidence separately; do not infer rights from possession of a photo.
6. Export all task images/annotations as COCO, retaining custom attributes and images with no boxes. Extract the annotation JSON. Do not overwrite the original draft packet.

CVAT's [COCO documentation](https://docs.cvat.ai/docs/dataset_management/formats/format-coco/) describes the exchange format. The image-level review CSV is a Shellfie sidecar; it is not inferred from an empty COCO annotation list.

## Return reviewed annotations

```powershell
.venv\Scripts\python.exe -m ml.import_review data/curation/new-photos-v1 path/to/reviewed-instances.json path/to/completed-review.csv data/curation/new-photos-reviewed-v1
```

The importer validates image coverage, dimensions, prepared checksums, crab boxes, per-image reviewer/presence, and allowed species attributes. It rejects untouched draft review CSVs and contradictory negative-image labels. It keeps uncertain species null and writes a new collection, never training or assigning splits. `training_ready=false` remains until a separate provenance/rights/leakage admission audit.

## Optional FiftyOne inspection

`ml/review_fiftyone.py` lazily imports FiftyOne, so the app and inventory tools do not require it. Use a separate review environment with FiftyOne installed; do not change app/training dependencies just to inspect images.

```powershell
python -m ml.review_fiftyone data/curation/new-photos-v1 --dataset shellfie-new-photos-v1 --launch
```

The adapter loads `draft_crabs`, source identities and unreviewed tags into a new persistent local dataset. It refuses to overwrite an existing dataset. The database/service workflow has not been exercised here because FiftyOne is not installed in the existing environments; only the adapter's syntax/help path was checked. No database or server task is claimed complete.

If FiftyOne and a CVAT server are configured, the official [FiftyOne CVAT integration](https://docs.voxel51.com/integrations/cvat.html) supports sending an existing label field for editing and loading returned annotations. Keep returned edits distinct from approved training data. Explicitly configure the server and destination before sending images; no server address or credentials are assumed by this workflow.

## Human dependencies before milestone 5

- Reviewed crab boxes and species certainty for the new photos.
- Preserve the collected authorship/training-permission event; do not infer redistribution permission.
- Annotated video clips covering fast motion, camera shake, blur, overlap and exits/reentry, with stable crab identities.
- Access to original/prepared historical datasets when available, to extend duplicate/leakage checks beyond listed source hashes.

No data split, training, model promotion or real-world accuracy improvement is claimed by staging this packet.

## Capture-session confirmation (2026-12-07)

The user confirmed all 59 unique photos were taken in one session. This is recorded as `new-photos-v1-session-01` in the working labels/CSV/COCO and in `docs/qa/new-photos-v1/grouping-constraints.json`. All 60 source paths, including the duplicate alias, must remain in one split. No split has been assigned and no existing frozen assignment was changed.

This set supplies one independent session group, not 59 independent groups. Do not split it across training, validation, calibration and test; obtain independent sessions/sources for the other partitions. Individual crab identities and the number of individuals were not explicitly confirmed.
