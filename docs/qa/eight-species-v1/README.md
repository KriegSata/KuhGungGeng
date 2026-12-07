# Earlier eight-species dataset audit

Audited 2026-12-07 after the user supplied `C:\Users\User\Documents\crab pictures more\Crab picture`. Original files were read only. This inventory extends milestone 3 and supplies part of milestone 5's admission/leakage audit; it does not complete the independent baseline.

## Measured inventory

| Folder hint | Images |
|---|---:|
| Asian shore crab | 188 |
| Horn-eyed ghost crab | 253 |
| Mangrove land crab | 192 |
| Three-spot swimming crab | 192 |
| Blue swimming crab | 274 |
| Crucifix crab | 273 |
| Giant mud crab | 269 |
| Red frog / spanner crab | 266 |
| Total | 1,907 |

All images decode. There are 1,905 unique file hashes, 1,878 unique decoded images, two byte-identical duplicate pairs, 29 decoded-image duplicate groups and 49 dHash candidate groups (distance <=4). Candidates are not approved duplicate/observation groups.

[Inventory](inventory.jsonl), [summary](summary.json), [explicit folder map](folder-map.json). Inventory SHA-256: `f760988084e261a0cc8b2e535fb2965607bff8d897fcea49083e0e2261171b97`. Folder mapping supplies hints only; `species_id` remains null and split remains unassigned. It deliberately handles the Asian folder and the incomplete Crucifix folder parenthesis instead of relying on the old folder-name parser.

## Admission issues and overlap

- **Hold all 188 Asian-folder images for species review.** 184 filenames start with `Varuna_litterata`, conflicting with the registered `hemigrapsus-sanguineus` hint. Neither name has been promoted to a reviewed label.
- Visual triage of ten priority examples found a text-caption screenshot (`OLD-03`) and an IDE screenshot (`OLD-04`). Exclude these from future classifier admission without deleting source files. Two other screenshots contain figure markings. See [visual findings](visual-findings.json).
- One cross-folder dHash candidate group contains three visually different scenes. It does not establish a duplicate, wrong label or shared identity.
- Against the 59 frozen reviewed photos: **zero source-byte, canonical decoded-image or dHash-near matches**. The original 60-path new-photo inventory also had zero byte matches. This does not establish capture/source independence.
- Against all five historical QA manifests (648 rows including repeated references): zero source-byte matches. Those manifests generally lack decoded/perceptual hashes, so no decoded/perceptual comparison to their images is claimed.
- The user confirmed authorship and training permission for this collection: [provenance event](provenance-training-permission.json). Do not re-ask. Redistribution permission and capture-session identities were not supplied. The original audit snapshot remains unchanged; a new provenance-applied manifest is at `data/curation/eight-species-provenance-v1/records.jsonl`.
- The user referenced an earlier training run at `best.pt`. [Checkpoint inspection](../classifier-diagnostic-v1/README.md) recovered the eight-class training configuration and historical aggregate metrics, but not per-image splits. Its recorded Desktop data path no longer exists; no original split manifest was found. A training run does not identify a photographic capture session.
- [Admission plan](admission-plan-v1.json): permission recorded for all 1,907 sources; two non-photo screenshots excluded from future classifier admission, 186 remaining Asian-folder images held for species conflict, and 1,719 pending label/group review. No source deleted, labels approved, splits assigned or training started. The current conservative same-creator rule connects these user photos with the frozen new-photo training shard; do not use them as independent validation/test without revisiting the grouping policy on evidence.

Detailed results: [overlap summary](overlap-audit/summary.json), [per-image audit](overlap-audit/audit.jsonl), [review queue](overlap-audit/review-priorities.csv). No split was assigned or frozen assignment altered; no training or accuracy claims were made.

Local review sheets: `data/curation/eight-species-v1/priority-review/priority-01.jpg` and `priority-02.jpg`; stable `OLD-01` through `OLD-10` IDs in `index.json`. These IDs are separate from the already approved 1-59 new-photo review.

## Reproduction and checks

Use a new output version when rerunning; the tools refuse overwrites. The first inventory command already completed and need not be repeated unless sources change.

```powershell
.venv\Scripts\python.exe -m ml.inventory_photos 'C:\Users\User\Documents\crab pictures more\Crab picture' docs/qa/eight-species-v1 --historical docs/qa/new-photos-v1/inventory.jsonl
.venv\Scripts\python.exe -m ml.audit_folder_dataset docs/qa/eight-species-v1 docs/qa/eight-species-v1/folder-map.json docs/qa/eight-species-v1/overlap-audit --reference data/curation/new-photos-frozen-v1/frozen.jsonl --reference docs/qa/manifests/heldout.jsonl --reference docs/qa/manifests/fish-heldout.jsonl --reference docs/qa/manifests/qa100.jsonl --reference docs/qa/manifests/verifier-train-sources.jsonl --reference docs/qa/manifests/verifier-validation-sources.jsonl
.venv\Scripts\python.exe -m pytest tests/test_folder_dataset_audit.py -q
```

Three focused tests passed: conflicts cannot silently become trusted labels/splits; frozen-reference assignments remain traceable; changed manifests, unmapped folders and overwritten versions fail. Outputs preserve source inventory bytes.

Next: resolve the held folder's species identity and remaining label/group review, recover original assignments if available, then finalize admission. Authorship/training rights and the `best.pt` location are already recorded. Unknown per-image model exposure prevents treating a newly random subset as an independent baseline or sealed test. Reviewed independent evaluation groups and annotated motion videos are still needed. A [59-crop classifier diagnostic](../classifier-diagnostic-v1/README.md) has been captured without changing the active model.
