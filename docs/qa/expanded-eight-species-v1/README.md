# Expanded eight-species collection: resume record

Current training preparation: [v2 dataset and resume](../training-dataset-v1/README.md). 5,341 admitted photos including59 originals;119 held for suitability/completeness. Issued box/species review complete. Grouped holdouts support two species only;user has no further independent media/group records yet. No new review packet or training run is pending approval.

Current human progress: **5,401 fully box/species-approved photos / 5,816 boxes; 1,067 exclusions. The issued box/species review queue is complete.** Final species-only reply excludes EXP-05217 and EXP-05517 and confirms all seven individuals in EXP-05230 (A-C) and EXP-05279 (A-D) as three-spot swimming crab (`portunus-sanguinolentus`). Geometry is unchanged. All main, correction and species-only sessions are feedback_applied; no box/species cases or ID clarifications remain. Current revision `full-box-review-v1/review-feedback-v28/`; candidate 6,547 photos / 6,918 boxes / 105 missing cases, including unreviewed deferred copies. All 1,146 deferred repeats inherit no approval. Suitability, crowded-instance completeness and related-image grouping remain admission dependencies. No dataset training, model or frozen-split changes.

Historical final main packet: the 364-photo PDF has been reviewed and its feedback applied. All issued main and correction packets are closed. Use current-review-state.json and the status above; older PDFs and generation counts below are archival.

2026-12-07. Source: `C:\Users\User\Documents\new crab picture`. The user added seven species folders alongside the 1,000 downloaded Asian shore photos. This supersedes the assumption that this directory contains only the flat 1,000-photo download. Originals were preserved; the old mislabelled Asian folder was not included.

## Inventory and effective class counts

| Species hint | Source files | Unique decoded images |
|---|---:|---:|
| Mangrove land crab | 1,000 | 999 |
| Crucifix crab | 1,096 | 1,076 |
| Asian shore crab | 1,000 | 1,000 |
| Horn-eyed ghost crab | 999 | 999 |
| Blue swimming crab | 1,096 | 1,077 |
| Three-spot swimming crab | 742 | 742 |
| Red frog / spanner crab | 1,087 | 1,061 |
| Giant mud crab | 1,076 | 660 |
| Total | **8,096** | **7,614** |

All 8,096 images decode. There are 8,076 distinct file hashes, 20 exact duplicate groups, 478 decoded-image duplicate groups and 523 near-duplicate candidate groups. No exact/decoded/near candidate group crosses the folder-species hints. There are 482 duplicate aliases beyond the 7,614 decoded representatives. Giant mud crab has substantially fewer unique examples than its folder count suggests; do not treat repeated images as additional support.

[Inventory](inventory.jsonl), [inventory summary](summary.json), [overlap audit](overlap-audit/summary.json), [explicit folder/root map](folder-map.json). Source-byte hashing was performed for every file; 2,737 decoded identities were reused only after exact byte matches. The indexed radius-4 dHash search was tested against brute-force connected components, including transitive/identical cases. Near matches remain review candidates.

Inventory SHA-256: `c1ef68d326573abffb13a6cb886c0e6a969cc3b6b08d7d7ec6ad726cf7c6818e`.

Historical comparisons include the older 1,907-image inventory, the frozen 59-photo training shard and five QA source manifests. Combined reference hits: 1,725 source-byte matches, 1,906 decoded-image matches and 2,037 images with near-match candidates. These counts overlap. Prior model exposure and original train/validation assignments remain unresolved; this collection cannot automatically become fresh held-out evaluation.

## Permission, provenance and curation

The user explicitly stated: "they in this codebase if im not wrong, i took them, you have my permission". [Saved event](provenance-training-permission.json) `expanded-eight-species-training-permission-01` binds the statement to this exact inventory. Do not ask training permission again or infer species/box approval from it.

The codebase search found no additional collection logs for the other six species. Source records found:

- Root `sources.jsonl`: all 1,000 Asian shore photos, retaining original attribution, photo license, observation/observer grouping and source URLs.
- Three-spot `collection_log.csv`: 742 successful downloads matched by content hash; failed, duplicate and skipped-license log rows were not admitted as photos.

Structured source credits/licenses remain attached alongside the user statement. 608 unique images carry a source-license-use review flag; this is separate from requesting user permission. Another 5,872 unique images currently have no recorded capture/observation groups beyond the supplied user statement. Do not invent session IDs or independent splits.

Local collection: `data/curation/expanded-eight-species-v1/curation.jsonl`, SHA-256 `f068b421c7e5caa85f0b98c0a5e4b04091b59a1cece4afd4e1b927e4354caae4`. All 7,614 records keep aliases, folder/species hints and provenance evidence; `species_id=null`, `verification_status=unreviewed`, `split=unassigned`. Source permission does not promote labels or expert status. [Curation summary](curation-summary.json). Editable human species queue: `data/curation/expanded-eight-species-v1/species-review.csv`.

## Full-collection box pass complete

Open `data/curation/expanded-eight-species-v1/full-box-review-v1/index.html`: **all 7,614 unique images processed; 6,598 have draft boxes; 1,016 require manual boxes/presence decisions**. There are 67 species PDFs covering every image plus nine missing-box PDFs. [Full review guide](full-box-review.md), [verified summary](full-box-review-summary.json). The original pass has 7,066 proposals; the latest full candidate has 7,065 after replacing EXP-00004's duplicate boxes with one corrected box, now user-approved; its species was subsequently approved with all first 12 labels.

Human verification began with the two-page `start-here-12.pdf`, EXP-00001–EXP-00012. User replied `4 only 1 specie 2 boxes,`. Correction/event/full native-and-preview candidates: `full-box-review-v1/review-corrections-v1/`; user subsequently approved `EXP-00004-corrected.pdf` with "Box is correct". [Saved approval](EXP-00004-box-approval.json); latest COCO/record copies in `review-corrections-v1/box-approved-v1/`. No species identity or other-image approval inferred. Seven focused tests and all-image/PDF geometry/coverage/checksum checks passed. Existing approved 59-photo manifest, active classifier and old 96-image revision hashes unchanged. No training occurred.

## Earlier 96-image corrected batch

**Open `data/curation/expanded-eight-species-v1/box-revisions-v2/corrections-only-23.pdf`** for the four-page correction review, or `corrected-review-96.pdf` in the same directory for all 96 photos (16 pages, 12 per species). Green boxes and explicit species hints remain **proposals**. Numbering is unchanged from the original expanded packet and separate from the earlier approved 59-photo review; stable EXP IDs and source mappings are retained.

[Feedback 1](box-feedback-01.json) records the user's original correction list; [feedback 2](box-feedback-02.json) adds #64. The revision changes 23 images: 1, 2, 6, 7, 8, 9, 26, 27, 30, 32, 33, 35, 37, 38, 39, 40, 64, 65, 69, 70, 74, 78, 90. Twenty missing images now have draft boxes; wrong-subject boxes #9/#33 were replaced and #38's extent adjusted. #40 and #64 were additional missing cases found on inspection; #64 was subsequently explicitly reported by the user. The result has **116 proposed boxes on all 96 images**, preserving 78 untouched annotations exactly. No unmentioned box, species hint or new draft is approved.

Review flags: #7 is a photograph of a phone-screen image; #35/#65/#70 show shells/remains and require a training-use decision. #38 has a possible partial subject at the edge. #74 has five proposed instances and #90 twelve; crowded-instance boundaries/counts need review. #32 contains one crab, correcting earlier commentary. All COCO species labels remain `unknown`, and changed box extents remain `pending`; none of these cases becomes an automatic negative.

[Current revision summary/checksums](box-revision-summary.json): COCO SHA-256 `8f05d89f7410ca24b23b46a838650afe9dd1fb3b78028c83ea958d3cc88532f5`. Source patches: [v2](box-corrections-v2.json); v1 is preserved as an initial visual draft, superseded by improved #27 limb coverage. Local `box-revisions-v2/review-session.json` binds pending review to this version. Original images/COCO/PDF and approved frozen 59-photo training shard are unchanged.

| Packet numbers | Species hint |
|---|---|
| 1-12 | Mangrove land crab |
| 13-24 | Crucifix crab |
| 25-36 | Asian shore crab |
| 37-48 | Horn-eyed ghost crab |
| 49-60 | Blue swimming crab |
| 61-72 | Three-spot swimming crab |
| 73-84 | Red frog / spanner crab |
| 85-96 | Giant mud crab |

Historical original packet: the local YOLOE model generated 81 proposals on GPU, covering 76/96 images. Its 20 unboxed images were 1, 2, 6, 7, 8, 26, 27, 30, 32, 35, 37, 39, 40, 64, 65, 69, 70, 74, 78, 90; all now have v2 proposals. Original multiple-box images 4, 53, 59, 85, 88 still need duplicate/partial-instance review. Other existing boxes may cut off visible legs/claws and also need review. No missing draft has become a detector negative.

All species hints and box extents still need human review. The source proposer/packet output does not establish detection recall, species accuracy or motion tracking performance. No model training, Cleanlab run or promotion occurred.

Local packet: `data/curation/expanded-eight-species-v1/priority-packet/`, including images, image ZIP, COCO drafts, CVAT labels, mapping and review CSV. Sheets: `priority-sheets/`. Optional CVAT task schema now supports `user_reviewed` independently of `expert_reviewed`; no server task/service/database was created.

[Review session/checksums](priority-review-summary.json), [packet/model settings](priority-packet-summary.json). Draft COCO SHA-256: `31a2a1fec734e3aa3a706881af5f648cdef7452ce0c28ed135cf974c909a59c3`. PDF SHA-256: `3dca84b66e28f589c36dcc714f7f97ead0bf18f1b975b69fe7ee6b22636ff1cd`. Empty CSV review fields remain unreviewed; approval must identify the revision/scope actually checked.

## Completed checks and next action

Eleven distinct focused test cases passed across inventory, folder audit, review collection and packet preparation. They cover exact indexed grouping equivalence, cache invalidation, root-folder labels, provenance/alias retention, permission/checksum binding, unreviewed drafts and user-review schema support. Packet image/ZIP/annotation coverage and fingerprints were verified separately. Existing backend/frontend suites were not repeated for data-only tooling changes.

Next: use the full-collection index for human verification, including the EXP-00004 one-box correction and missing-box queue; reconcile observation/source groups and license-use flags, then freeze admitted train/validation/calibration/test groups without moving the original 59-photo training shard. Obtain independently reviewed development/calibration/test data and annotated motion videos where current evidence is insufficient. Cleanlab must use grouped out-of-fold training predictions; no random split of possibly model-exposed images may be called fresh independent evaluation.

Box-correction checks: eight focused tests passed (`.venv/Scripts/python.exe -m pytest tests/test_revise_review_boxes.py -q`). They cover multiple instances, unknown species retention, untouched objects, stale source/image references, packet numbering and rejection of implicit negatives. PDF page trees verified at 16/4 pages with Pillow; all 96 images have proposals. Source COCO, frozen 59-photo manifest and active classifier fingerprints match previous records. No new model training occurred. Workspace `crab photos/` is already prepared/exported as 59 unique training images (60 source files), all in one group; this is dataset inclusion, not completed retraining.

Reproduction uses new versioned destinations; do not rerun these completed jobs unchanged:

```powershell
.venv\Scripts\python.exe -m ml.inventory_photos 'C:\Users\User\Documents\new crab picture' docs/qa/expanded-eight-species-v1 --historical docs/qa/eight-species-v1/inventory.jsonl --historical data/curation/new-photos-frozen-v1/frozen.jsonl --historical docs/qa/manifests/heldout.jsonl --historical docs/qa/manifests/fish-heldout.jsonl --historical docs/qa/manifests/qa100.jsonl --historical docs/qa/manifests/verifier-train-sources.jsonl --historical docs/qa/manifests/verifier-validation-sources.jsonl --identity-cache docs/qa/eight-species-v1/inventory.jsonl --identity-cache 'C:\Users\User\Documents\new crab picture\sources.jsonl'
.venv\Scripts\python.exe -m ml.audit_folder_dataset docs/qa/expanded-eight-species-v1 docs/qa/expanded-eight-species-v1/folder-map.json docs/qa/expanded-eight-species-v1/overlap-audit --reference docs/qa/eight-species-v1/inventory.jsonl --reference data/curation/new-photos-frozen-v1/frozen.jsonl --reference docs/qa/manifests/heldout.jsonl --reference docs/qa/manifests/fish-heldout.jsonl --reference docs/qa/manifests/qa100.jsonl --reference docs/qa/manifests/verifier-train-sources.jsonl --reference docs/qa/manifests/verifier-validation-sources.jsonl
.venv\Scripts\python.exe -m ml.assemble_review_collection docs/qa/expanded-eight-species-v1 docs/qa/expanded-eight-species-v1/overlap-audit docs/qa/expanded-eight-species-v1/provenance-training-permission.json data/curation/expanded-eight-species-v1 --per-class 12
.venv-training\Scripts\python.exe -m ml.prepare_review data/curation/expanded-eight-species-v1/priority-inventory data/curation/expanded-eight-species-v1/priority-packet --draft-boxes
.venv\Scripts\python.exe scripts/render_photo_review.py data/curation/expanded-eight-species-v1/priority-packet data/curation/expanded-eight-species-v1/priority-sheets
.venv\Scripts\python.exe -m ml.revise_review_boxes data/curation/expanded-eight-species-v1/priority-packet data/curation/expanded-eight-species-v1/priority-packet/draft-coco.json docs/qa/expanded-eight-species-v1/box-corrections-v2.json data/curation/expanded-eight-species-v1/box-revisions-v2 --partial
.venv\Scripts\python.exe scripts/render_photo_review.py data/curation/expanded-eight-species-v1/priority-packet data/curation/expanded-eight-species-v1/box-revisions-v2/sheets --annotations data/curation/expanded-eight-species-v1/box-revisions-v2/annotations.json --proposed
.venv\Scripts\python.exe scripts/render_photo_review.py data/curation/expanded-eight-species-v1/priority-packet data/curation/expanded-eight-species-v1/box-revisions-v2/correction-sheets --annotations data/curation/expanded-eight-species-v1/box-revisions-v2/annotations.json --proposed --numbers 1 2 6 7 8 9 26 27 30 32 33 35 37 38 39 40 64 65 69 70 74 78 90
```
