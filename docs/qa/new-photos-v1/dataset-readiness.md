# Milestones 4-5: approved collection and dataset readiness

Updated 2026-12-07. All 59 unique photos now have user-confirmed species and explicitly approved corrected box extents. The user selected **All 59 boxes in the PDF**. Approval event `box-approval-all59-v1` references draft annotation checksum `a83cd8e82b88bd44ae33140f0b51c1f0403610da9ad9690283d27e4c57dac4f8`.

## Completed artifacts

| Artifact | Local path |
|---|---|
| Approved annotations/CSV/event | `data/curation/new-photos-v1/box-revisions-v1/approved-v1/` |
| Reviewed image/object collection | `data/curation/new-photos-reviewed-v1/reviewed.jsonl` |
| Frozen session-preserving manifest | `data/curation/new-photos-frozen-v1/frozen.jsonl` |
| Frozen checksums, coverage and gaps | `data/curation/new-photos-frozen-v1/readiness.json` |
| Single-class detector images/labels | `data/curation/new-photos-detector-v1/` |

These local data outputs are Git-ignored; summaries, plan and provenance pointers are kept in this directory. Originals, earlier drafts and pre-existing training files were preserved.

## Verified results

- 59 unique images, 59 reviewed boxes: 20 `portunus-pelagicus`, 39 `portunus-sanguinolentus`.
- Species status remains **user_reviewed**, not expert-reviewed. Training permission is `permission-on-file` based on the user's authorship/permission reply; no redistribution permission inferred.
- One confirmed capture session, one connected leakage group, **all 59 assigned to train** in a new frozen version. Duplicate source alias remains linked to that group. No existing dataset assignment was moved.
- Source checksums, EXIF-transposed geometry, review status and training rights passed audit.
- Detector export uses one class `0: crab`, normalized **center** xywh, one label file per image with support for multiple objects and explicitly reviewed negative images. Unknown crab species remain positive detector objects.
- Calibration and sealed-test images are excluded from training export. A usable training config requires reviewed positive images in both training and an independent validation partition; the current export has no `data.yaml`.

## Actual data gaps

| Requirement | Available in this collection |
|---|---|
| Independent training groups for grouped out-of-fold Cleanlab predictions | 1; insufficient for grouped cross-validation |
| Validation/calibration/test groups | 0 / 0 / 0 |
| Species represented | 2 of the 8 registered classifier species |
| Non-crab negatives | 0 |
| Unknown crab-species rejection examples | 0 |
| Annotated tracking videos | None established |

The current dataset cannot provide the planned independent baseline, calibration, sealed evaluation or tracking measurements. Do not randomly split this session or use its training images as independent evaluation. No training, Cleanlab run, model promotion or accuracy improvement is asserted.

The earlier eight-species source dataset has now been located and [audited](../eight-species-v1/README.md): 1,907 images, with user-confirmed authorship/training permission. Its original per-image split manifest was not recovered, including from the saved `best.pt` training metadata. Labels/grouping need review; the shared creator connects it with this training shard under the current conservative policy. It does not yet supply independent evaluation data. A [classifier-only diagnostic](../classifier-diagnostic-v1/README.md) on this 59-image shard is now saved; it is not independent evaluation.

## Reproduction

Choose new versioned output paths if repeating commands; outputs refuse overwrite.

```powershell
.venv\Scripts\python.exe -m ml.import_review data/curation/new-photos-v1 data/curation/new-photos-v1/box-revisions-v1/approved-v1/annotations.json data/curation/new-photos-v1/box-revisions-v1/approved-v1/review.csv data/curation/new-photos-reviewed-v1
.venv\Scripts\python.exe -m ml.freeze_reviewed_dataset data/curation/new-photos-reviewed-v1/reviewed.jsonl 'crab photos' data/curation/new-photos-frozen-v1 --plan docs/qa/new-photos-v1/session-plan-v1.json
.venv\Scripts\python.exe -m ml.export_crab_detection data/curation/new-photos-frozen-v1 data/curation/new-photos-detector-v1
```

Focused checks: 6 import tests, 4 freeze tests, 3 detector-export tests passed. They exercise user-review retention without expert promotion, pending-box rejection, conflicting-session splits, checksum changes, unknown crabs, multiple boxes, negative images, center-coordinate conversion, and missing-validation behavior. They do not measure recognition accuracy.

## Resume next

Use the saved older-dataset provenance/admission audit; resolve its held species folder and original assignments if recoverable, and obtain reviewed independent evaluation data. Audit groups before merging with this frozen training shard. Complete milestone 5's independent baseline, then grouped Cleanlab review and candidate training. The current images do not need another round of species, box or ownership confirmation.
