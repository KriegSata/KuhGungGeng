# Assisted review workflow

Current training preparation: [v2 dataset and resume](qa/training-dataset-v1/README.md). 5,341 admitted photos including59 originals;119 held for suitability/completeness. Issued box/species review complete. Grouped holdouts support two species only;user has no further independent media/group records yet. No new review packet or training run is pending approval.

Use this workflow to apply pending feedback. Completed detector, download, inventory, duplicate and GPU jobs must not be repeated.

Historical final main packet: [364 photos /61 pages](../data/review/crab-review-06407-07614-assisted-v1.pdf), now feedback_applied through v25. Its original1208-ID scope defers844 repeats. All collection IDs have been issued or grouped; read the focused pending scopes above.

Historical main review: [698 representative photos /117 pages](../data/review/crab-review-05407-06406-assisted-v2.pdf), now feedback_applied through v24. Its original1000 scope deferred302 repeats. Read the current follow-up above; do not request approval of this entire packet again.

Review **BLUE A/B/C boxes and the species hint**. Orange **R1/R2** boxes are detector references, not additional crabs or separate approval targets. Blue ASSISTANT DRAWN boxes are visual drafts; ASSISTED DRAFT boxes are model suggestions checked visually. None is approved by its color. Send exceptions by EXP ID and blue box letter. The user's existing unmentioned-photo policy applies only to displayed, boxed photos in this matching packet after a review reply. Omitted copies receive no approval, species decision or training admission automatically.

Historical preparation note: ten dense piles originally had empty blue layers. Their final decisions are already applied; this is no longer a pending review request. Empty geometry never confers approval or a detector-negative label.

## Completed evidence

Current human progress: **5,401 fully box/species-approved photos / 5,816 boxes; 1,067 exclusions. The issued box/species review queue is complete.** Final species-only reply excludes EXP-05217 and EXP-05517 and confirms all seven individuals in EXP-05230 (A-C) and EXP-05279 (A-D) as three-spot swimming crab (`portunus-sanguinolentus`). Geometry is unchanged. All main, correction and species-only sessions are feedback_applied; no box/species cases or ID clarifications remain. Current revision `full-box-review-v1/review-feedback-v28/`; candidate 6,547 photos / 6,918 boxes / 105 missing cases, including unreviewed deferred copies. All 1,146 deferred repeats inherit no approval. Suitability, crowded-instance completeness and related-image grouping remain admission dependencies. No dataset training, model or frozen-split changes.

- Existing inventory had already grouped 482 decoded aliases among 8,096 source files. The new screen compares the 7,614 review representatives across rotation, mirroring, resizing and selected crops.
- Perceptual hashes retrieve candidates. Strong aligned pixel/edge agreement verifies repeated views; ORB registration handles some transformed copies. Similar appearance alone does not remove a photo. A wider new view cannot be discarded in favor of a smaller earlier crop. Blank images and changed views fail strict verification. Some repeats will remain; this is a conservative screen, not a complete duplicate detector.
- Screened EXP-05407–07614: **1,146 verified repeated views**. Current scope: **302 deferred / 698 displayed**. Remaining EXP-06407–07614: **844 repeat candidates deferred in its preparation plan / 364 retained representatives**. The latter plan has not been issued as another human-review session.
- Current blue suggestions used the existing local YOLOE segmentation model on the RTX 5060, FP16, 960px, original plus mirrored input, batched with smaller-batch OOM retry. This is two views of the same model, not an independent detector ensemble. Cached per-photo files prevent repeated GPU inference.
- All 698 displayed photos were visually checked during preparation. **433 photos received nonempty assistant visual redraws**; ten unresolved piles have explicit empty drafts. Current packet: **688 boxed photos / 885 blue box drafts**, ten unresolved. The original scope had 146 missing orange proposals; the changed display scope means those counts are not a controlled accuracy comparison.
- Revised PDF: 117 pages / 36,854,439 bytes. Every preview checksum checked; every page independently rendered and compared to its source chunk. Source annotations outside the 698 displayed IDs, human CSV, exclusions and the other two pending sessions are preserved. **3,922 photos / 4,158 objects remain approved; 419 exclusions**. No training or active-model change.
- **21 focused tests passed** across assisted review and existing bulk review tooling, including preserving earlier duplicate registries and keeping assistant species suggestions unreviewed. No measured end-to-end species accuracy or reduction in correction rounds is claimed yet.

Authoritative paths under `data/curation/expanded-eight-species-v1/full-box-review-v1/`:

- `current-review-state.json`: current annotation pointers and pending sessions.
- `review-packets/05407-06406-assisted-v2/`: selection, manual overrides, packet records, blue native/preview COCO, orange references, duplicate groups and verification.
- `assisted-review-v1/duplicates-05407-07614.json`: completed transform/pixel proofs, source hashes, matches and transforms. `features.json` caches fingerprints.
- `assisted-review-v1/gpu-proposals/`: completed 698-photo two-view inference; reuse it.
- `review-packets/06407-07614-assisted-plan-v1/`: published364-photo selection, GPU cache, manual overrides, packet records, COCO candidates, references, duplicate ledger, event and verification. The selection was bound to v20 and is now published; do not replan or overwrite its immutable artifacts.

## Historical generation commands (completed; do not rerun)

The following commands document the completed364-photo job. Do not rerun them or reapply its current selection after feedback changes. For a genuinely new collection, use new output paths and existing cached proofs where valid. Only scan new or changed input; a changed algorithm needs a new cache directory. Group verified copies reversibly; never delete originals or silently reuse a duplicate's human decisions. Use the group map later to prevent related images crossing training/evaluation splits. Unknown capture sessions and license/use issues still require resolution before freezing datasets.

```powershell
$reviewRoot = 'data/curation/expanded-eight-species-v1/full-box-review-v1'
$reviewPlan = "$reviewRoot/review-packets/06407-07614-assisted-plan-v1"
$duplicateProofs = "$reviewRoot/assisted-review-v1/duplicates-05407-07614.json"

# Replan from current decisions before doing new work; no inference here.
.venv/Scripts/python.exe -m ml.prepare_assisted_review plan $reviewRoot $duplicateProofs $reviewPlan --start 6407 --end 7614

# Run only when preparing that next packet. Cached proposals are reused.
.venv-training/Scripts/python.exe -m ml.review_assist_gpu $reviewRoot "$reviewPlan/selection.json" "$reviewPlan/gpu-proposals" --batch-size 4
.venv/Scripts/python.exe -m ml.prepare_assisted_review inspect $reviewRoot "$reviewPlan/selection.json" "$reviewPlan/gpu-proposals" $reviewPlan
```

Then the assistant views `inspect-*.jpg`, checks each individual and full visible legs/claws, and writes `manual-overrides.json` in the plan directory:

```json
{
  "boxes": {"6407": [[0.12, 0.08, 0.91, 0.95]]},
  "visually_checked": [6407],
  "part_or_molt_use_review": [],
  "crowd_completeness_review": [],
  "low_visibility_review": [],
  "unresolved_crowds": []
}
```

Coordinates are normalized `[left, top, right, bottom]` in EXIF-oriented native coordinates. This is a format example, not a real proposed box or completed visual check. Override only where needed. Empty overrides explicitly mean unresolved geometry. Check every contact-sheet photo before adding its ID to `visually_checked`. Overlapping fragment unions can merge real crabs; split actual individuals before publishing, and flag unresolved counts rather than boxing an entire pile as one crab. Parts/cooked specimens still need suitability review; species hints remain untrusted.

```powershell
.venv/Scripts/python.exe -m ml.prepare_assisted_review publish $reviewRoot "$reviewPlan/selection.json" "$reviewPlan/blue-candidates.json" "$reviewPlan/manual-overrides.json" $reviewPlan 'data/review/crab-review-06407-07614-assisted-v1.pdf'
```

Publishing requires the source state to match its planning checksum and preserves human decisions. It validates previews and every PDF page before updating the current pointer. Public PDF names and cached chunk bindings are immutable; use a new revision for later redraws. Replacing an existing pending packet requires `plan --replace-session PATH` and the entire matching scope; other pending sessions remain untouched. Do not apply feedback from the superseded orange packet to this blue layer without reconciling its scope and letters.

After each milestone, update the implementation handoff, current review summary and scoped session. Human box/species review, source/use approval, grouped splits, calibration and model training remain distinct steps.
