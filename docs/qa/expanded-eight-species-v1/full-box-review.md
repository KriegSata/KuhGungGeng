# Complete-collection box review

Current training preparation: [v2 dataset and resume](../training-dataset-v1/README.md). 5,341 admitted photos including59 originals;119 held for suitability/completeness. Issued box/species review complete. Grouped holdouts support two species only;user has no further independent media/group records yet. No new review packet or training run is pending approval.

Current human progress: **5,401 fully box/species-approved photos / 5,816 boxes; 1,067 exclusions. The issued box/species review queue is complete.** Final species-only reply excludes EXP-05217 and EXP-05517 and confirms all seven individuals in EXP-05230 (A-C) and EXP-05279 (A-D) as three-spot swimming crab (`portunus-sanguinolentus`). Geometry is unchanged. All main, correction and species-only sessions are feedback_applied; no box/species cases or ID clarifications remain. Current revision `full-box-review-v1/review-feedback-v28/`; candidate 6,547 photos / 6,918 boxes / 105 missing cases, including unreviewed deferred copies. All 1,146 deferred repeats inherit no approval. Suitability, crowded-instance completeness and related-image grouping remain admission dependencies. No dataset training, model or frozen-split changes.

Historical final main packet: the 364-photo PDF has been reviewed and its feedback applied. All issued main and correction packets are closed. Use current-review-state.json and the status above; older PDFs and generation counts below are archival.

Historical automatic proposal pass (superseded by the current human-reviewed revision above): The requested automatic proposal pass and compilation are complete: **7,614 unique images processed, 6,598 with proposed boxes and 1,016 requiring manual box/presence review**. The original pass has 7,066 proposals; the current corrected candidate has 7,065 after merging EXP-00004's duplicate boxes. There are 67 species PDFs plus nine missing-box PDFs. Human verification remains pending. [Verified counts/checksums](full-box-review-summary.json).

## Review location and identities

Local output: `data/curation/expanded-eight-species-v1/full-box-review-v1/`.

- `start-here-12.pdf`: two-page starter for EXP-00001 through EXP-00012. This exact PDF is already sent for human verification; its checksum and record binding are in `starter-review-session.json`. Preserve it during compilation.
- `index.html`: full review entry point after compilation, linking species PDFs and missing-box PDFs.
- `pdfs/`: at most 120 photos per PDF, six per page. The complete species packets cover every unique image; missing-box packets repeat difficult cases for annotation.
- `review-index.csv`: stable EXP IDs, hints, box counts, earlier packet numbers and flags.
- `human-review.csv`: editable image-level human decisions. Pending fields are not approval. Compilation preserves existing responses.
- `draft-coco-native.json`: draft boxes in EXIF-oriented original-source coordinates. The source root is recorded in the file; a future loader must apply the same EXIF orientation.
- `draft-coco-review.json` and `images/`: boxes matched to compact JPEG review previews. These previews are not training exports. Keep native and preview coordinates separate.
- `records/`: per-image resumable proposal records, including native bounds, source/preview hashes, prior mapping and inference policy.
- `summary.json`: final counts, fingerprints and PDF index after full compilation.
- `review-corrections-v1/`: user feedback on EXP-00004, revised one-box PDF and full native/preview COCO candidates. This correction supersedes EXP-00004's two-box draft in the starter/species PDFs; the corrected box and its species are now user-approved as part of EXP-00001?EXP-00012. Latest approved-box native/review candidates and record are in `review-corrections-v1/box-approved-v1/`; original proposal artifacts remain preserved. Other images are unchanged.

**Use EXP IDs in replies.** Full-collection EXP IDs differ from the old packet's 1–96 numbering. Prior numbers are printed in captions where applicable; their mapping and corrected boxes are preserved. The separate approved 59-photo collection is unchanged.

## What the human verifies

Human review preference (explicit user request): **up to 1, 000 displayed photos per PDF after verified duplicate grouping**, six photos/page. Prepare and visually check blue assistant/model suggestions before issuing a packet. User verifies BLUE A/B boxes and species; ORANGE R1/R2 are references only in assisted packets. Original PDFs and EXP IDs remain preserved. A correction-list reply approves unmentioned displayed boxed photos in the matching reviewed packet; omitted copies and empty geometry do not inherit approval. Silence/requesting another packet is not approval. [Assisted workflow](../../crab-assisted-review.md); preferences: `full-box-review-v1/human-review-preferences.json`.

For every image, verify crab presence, the species hint, every visible crab instance and each box's extent, including visible legs/claws. Identify wrong-subject boxes, duplicate boxes, missed crabs and boxes cutting off visible parts. Box letters distinguish instances in crowded photos.

In historical packets, orange boxes are detector drafts. In assisted packets, review blue A/B boxes only; orange R labels are references, not extra instances. Blue candidates include both visual redraws and checked model suggestions. See the assisted workflow above. Historical color key: orange boxes are detector drafts. Blue boxes explicitly marked ASSISTANT DRAWN are assistant visual proposals, pending extent verification. Green boxes come from the earlier 96-image revision; review status is determined by recorded approvals, not color alone. Model scores and folder hints do not establish correct labels. A photograph without a proposal remains a missing-box review case; it is never automatically a negative. Unknown crab species keep crab boxes and an unknown species decision.

First reply received: `4 only 1 specie 2 boxes,`. It identifies EXP-00004's duplicate-instance problem, not a species identity or approval of other photos. The superseding one-box proposal is in `review-corrections-v1/EXP-00004-corrected.pdf`. The later reply `Box is correct` explicitly approves only that revised extent. [Saved approval](EXP-00004-box-approval.json) binds the PDF and source annotations; `human-review.csv` marks only EXP-00004 box-reviewed, with species initially unreviewed (subsequently approved in the first-12 batch). Preserve the originally sent starter PDF and do not repeat this box approval.

Review shell/remains, cooked specimens, phone-screen photographs and other unsuitable examples for intended training use. Existing source-license-use and capture-group flags remain separate from species/box approval. User training permission is already recorded.

For chat review, report the EXP ID, affected box letter and correction. State box and species approval separately. Example: `EXP-00005: box A covers the person; crab is at lower right. Species uncertain.` An explicit approval names the checked scope, for example `Approve boxes and species for EXP-00001–EXP-00012` only after all 12 were inspected.

For CSV review, enter canonical `species_id` and `species_review_status=user_reviewed` when confirmed; use `uncertain` for unresolved species. Mark confirmed box extents `box_review_status=reviewed`, supply reviewer/notes and explicitly record `crab_presence`. For corrections, retain pending status and describe the required edit. CSV notes do not change coordinates; corrected boxes need a new version before approval. Never claim expert verification from user review.

## Generation and compilation

Bundled local YOLOE checkpoint/prompt identities and configuration are recorded in `run.json`. Existing 96-image proposals are reused; 2,873 other images used serial CUDA inference and the remaining 4,645 used batches of eight with FP16 on the RTX 5060 at the user's request. Records distinguish the inference policies. Larger 960px inference retries primary misses. Batches shrink on CUDA memory exhaustion. No training, active model modification, automatic label approval or split assignment occurred.

The base pass is complete. The commands below are archival; do not run them for the current task. Use [the assisted workflow](../../crab-assisted-review.md) for upcoming packets:

```powershell
.venv-training/Scripts/python.exe -u -m ml.bulk_review generate data/curation/expanded-eight-species-v1/curation.jsonl 'C:\Users\User\Documents\new crab picture' data/curation/expanded-eight-species-v1/priority-packet data/curation/expanded-eight-species-v1/box-revisions-v2/annotations.json data/curation/expanded-eight-species-v1/full-box-review-v1 --batch-size 8
.venv/Scripts/python.exe -u -m ml.bulk_review compile data/curation/expanded-eight-species-v1/full-box-review-v1
```

Source/collection/model configuration and preview fingerprints must match before reusing saved records. Identical compiled PDF packets are reused; mismatched versions are rejected. Human responses and the starter PDF are preserved. Seven focused tests cover resumability, stale references, prior boxes, missing cases, batched source/result association, native/preview scaling and preservation of human CSV/PDF artifacts.

After verification, import only the explicitly reviewed scope, version corrections, resolve grouping/admission flags and freeze independent evaluation groups before training/model-selection claims. Producing draft boxes does not complete those requirements.
