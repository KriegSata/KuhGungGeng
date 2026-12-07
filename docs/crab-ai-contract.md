# Milestone 2: data, live-runtime and evaluation contract v1

Design contract, recorded 2026-12-06. This specifies future adapters; it does not assert they exist. Preserve the current photo API until a tested replacement is introduced.

## Dataset identity and annotation

- Inventory schema version: `shellfie.inventory.v1`. One row per source path, including invalid images. `asset_id` identifies that source entry; full SHA-256 identifies byte content independently. Record source-root key and relative path, bytes, decoded format, EXIF-transposed width/height, canonical decoded RGB hash, dHash, validation result, duplicate-group membership, available historical matches and limitations.
- Inventory never infers labels or rights. Defaults: `species_id=null`, `crab_presence=null`, `verification_status=unreviewed`, `training_rights=null`, `source_url=null`, `creator=null`, `license=null`, `split=unassigned`.
- Review schema: `shellfie.review.v1`. One record per unique usable content asset with path/hash mapping. Human review supplies image-level crab presence, review status and reviewer; each object has a stable object ID, normalized top-left `bbox_xyxy`, crab presence, nullable species ID, species-review status, occlusion/truncation and optional track ID. `unknown` is not a trained species class.
- Boxes: finite `0 <= x1 < x2 <= 1`, `0 <= y1 < y2 <= 1`, in the EXIF-transposed displayed image. Include visible shell/claws/legs consistently. Do not guess hidden anatomy. COCO exchange uses pixel top-left xywh; YOLO export converts to normalized center xywh. Conversions must be tested.
- No boxes in an unreviewed image means **not annotated**, not a certified negative. Only a reviewed `crab_presence=false` image becomes a detector negative with an empty label file. Untrained real crabs remain positive detector objects with unknown species.
- Species review levels distinguish `user_reviewed` from `expert_reviewed`. Explicit user-reviewed labels may be retained for experimental development without claiming expert verification or release approval.
- Reviewed data needs provenance, rights status and a review trail before training admission. Importing CVAT/FiftyOne annotations does not confer expert approval or permission.
- Canonical splits: `train`, `validation`, `calibration`, `test`, `unassigned`. Folder adapter maps `validation` to `val` only at export. Never regenerate frozen assignments to improve metrics; fail on conflicting assignments across connected leakage groups.
- Group by exact/canonical duplicate, reviewed near-duplicate, known source/photographer/observation and entire video recording. Automated near-duplicate matches are review candidates, not proof of identical subjects.
- Video annotations additionally require recording ID, frame index, timestamp in milliseconds, persistent object ID, visibility/occlusion and species certainty. No annotated video is present yet.

## Model metadata and adapters

Every candidate/runtime artifact records model checksum/version, task, immutable ordered class IDs, dataset-manifest checksum, preprocessing version (EXIF handling, RGB/BGR, resize/pad/crop, normalization, input size), runtime/provider/precision, supported batch shape and calibration-policy checksum.

- Detector adapter: `detect(image, proposal_floor) -> detections`. Each detection has frame-local ID, normalized xyxy box and explicit finite score in [0,1]. Single detector class is `crab`. Preserve recovery-range scores internally.
- Verification adapter: determine current crab-presence evidence independently of species acceptance. Failed/unevaluated evidence cannot authorize a public box. Raw low-confidence proposals may aid internal association; do not bypass verification or start public false tracks.
- Classifier adapter: `classify_batch(crops) -> logits_or_probabilities[B,K]` plus matching crop IDs. Stable class order is supplied in metadata. Validate finite shape and normalized probabilities; never silently substitute a truncated top-k vector.
- Prefer logits for temperature calibration. If only probabilities exist, explicitly record the log-probability transformation and numerical floor; do not describe it as original logits or reuse energy-rejection thresholds on it.
- Training/test selection and runtime adapter versions are separate from `approved_for_release`. Preserve existing experimental restrictions.

## Live frame and state contract

Request v2: existing image upload plus required stream UUID, client frame sequence, client monotonic capture timestamp and schema version. Server assigns receive timestamp and a stream generation. Client timestamps are not authoritative for expiry; use server monotonic time. Serialize updates per stream; reject/discard duplicate and out-of-order sequences without adding evidence. Never hold a global tracker lock across model inference.

Track identity: `(owner, stream_id, generation, track_id)`. Idle expiry, model/class-order changes and camera restarts create a new generation. States are bounded by configured stream and track counts and expired by elapsed time as well as processed updates.

Processing order:

1. Decode/quality check once; detect proposals at the internal recovery floor.
2. Associate in ByteTrack and record current detection/verification status.
3. Schedule only verified, adequate-quality crops for classification. New tracks classify immediately; uncertain tracks classify each eligible update; confirmed tracks recheck at configurable `N` processed frames or maximum elapsed interval. Initial experiments use `N=3`, maximum recheck age 2s.
4. Batch all due crops within the request. Never duplicate a cached probability observation as new evidence.
5. Update per-track EMA only on actual fresh classification results: `p_ema = alpha*p_new + (1-alpha)*p_previous`. Experiment with alpha 0.2–0.33 (roughly 5–10 effective updates), minimum 3 fresh results, provisional confidence .75 and top-two margin .15. All are development settings, not calibrated guarantees.
6. Publish a species only for a currently verified detection and a non-stale accepted aggregate. Recovered tracks must get a fresh classification before reusing a species label; ambiguity or contradictory evidence immediately suppresses the old label pending confirmation. Expire classification evidence after a configured time (initial experiment: 5s).

No current verified detection => no public predicted box. Internal lost tracks may retain bounded state. Detector scores and species probabilities are distinct; the latter are not probabilities of crab presence or novelty.

Response v2: schema version, sequence, stream generation, model/policy versions, processed timestamps, timing fields, and subjects. Each subject includes current verified normalized bounds, track ID, decision (`checking`, `identified`, `unsure`), nullable species ID/name, decision reason, aggregate top score/margin, fresh-update count, evidence age and whether classification ran this update. Missing verified detections yield an empty subjects list.

Full vectors stay in internal state/optional diagnostic artifacts; the public API need not expose them. The frontend renders server decisions, not another three-frame vote. Legacy v1 stays explicitly supported or fails clearly; never mix its agreement count with v2 evidence.

Timing fields in milliseconds: decode, detector, verification, association, classification, decision and server total. Record crop/detection counts, class-batch size, skipped classification count, runtime/device/precision, input size and warmup policy. Browser capture/upload/render timing is separate; do not equate model forward time with end-to-end latency.

## Evaluation protocol and gates

These are predeclared development acceptance gates, not measured outcomes or a release approval. Freeze them before comparing candidates. If insufficient data prevents assessment, report **not assessed**, not pass.

- Establish development baseline on reviewed validation photos/videos. Existing diagnostic QA may serve regression checks but cannot stand in for independently held-out accuracy evidence.
- Candidate selection uses validation; calibration fits temperature/thresholds; sealed test is used for final evaluation. Historical tuned-on test sets become development evidence, not fresh tests.
- Report support, per-species precision/recall/F1, macro-F1, confusion matrix, identification coverage (fraction named), selective accuracy (correct among named), unknown species false acceptance and non-crab false boxes. Report verified crab boxes separately from species names.
- Detection: one-to-one matching at IoU >=.5; report precision/recall and AP across IoU thresholds when enough annotations exist. Unknown crabs count as positives for crab detection.
- Tracking: matched ID switches, fragmentation, IDF1, lost duration and first correct stable name latency. Full clips are independent units. Stratify fast motion, moving camera, blur, overlap and exit/reentry; avoid treating correlated video frames as independent samples.
- Latency: fixed target environment, paired media, identical preprocessing, 5 warmup frames and at least 100 timed processed frames per condition when available. Report median/p95 and processed FPS, with single/multiple crabs. Include classification schedule and warm/cold distinction.
- Use recording/source-group bootstrap intervals for comparisons and binomial intervals for acceptance rates; report denominators. Small samples cannot establish broad robustness.

| Change | Initial acceptance gate on development data |
|---|---|
| Decoupling/optimization | >=20% lower median server latency, p95 no worse than baseline; detector recall drop <=2 percentage points, no supported species recall drop >5 points |
| EMA/Unsure | Fewer wrong named observations and label changes; selective accuracy no worse, identification coverage drop <=5 points; report coverage even when abstention improves apparent accuracy |
| Creation thresholds | Fewer false tracks on negatives, recall loss within 2 points |
| Recovery/buffer | Fewer ID switches/short-gap fragments; no increase in wrong-person/crab label transfers on annotated challenge clips |
| Unknown rejection | Unknown species named rate <=5%, non-crab false-box rate <=5% on independent examples; report confidence bounds and flag insufficient support |
| Conversion | Same class mapping/decisions, no nonfinite values; documented float32 probability tolerance (initial absolute 1e-4), quantized/FP16 tolerance established separately with paired decision/accuracy checks |

All quality regressions must be reported even if a speed gate passes. Changing gates after seeing results requires a documented reason and a new independent assessment, not relabeling a failed experiment as success.

## Blocking dependencies

Current (2026-12-07): issued box/species review is complete. [Admitted v2 dataset](qa/training-dataset-v1/README.md) freezes5,341 photos with group-safe train/validation/calibration/test assignments and119 suitability holds. Six species remain train-only;the partial classifier baseline covers two species. Full evaluation, reviewed negatives/unknowns and tracking clips remain unavailable. The paragraphs below are historical records,not current annotation requests.

Latest update 2026-12-07: the expanded source folder now contains 8,096 valid files/7,614 decoded representatives across all eight species. User training permission is saved for the checksum-bound collection. [Expanded curation/review](qa/expanded-eight-species-v1/README.md) provides source evidence and a 96-image first annotation packet; the new collection has not yet completed human species/box/group review. Twenty packet images have no proposed box. Do not treat folder names, source research-grade status or permission as reviewed labels. Previous 59-photo approval/training assignment stays intact; the older mislabelled Asian folder is excluded from the expanded root. Independent baseline/calibration/video evidence is still pending.

Update 2026-12-07: all 59 new photos have user-reviewed species/boxes and explicit authorship/training permission; their one capture session is frozen wholly in training. A fresh multi-session labeled evaluation set and annotated videos remain unavailable. Development tooling can proceed now; data-dependent selection, calibration, accuracy/tracking acceptance and model promotion remain pending.

The older eight-species folder is now available and [inventoried](qa/eight-species-v1/README.md): 1,907 decodable images. The user confirmed authorship and training permission; that evidence is saved and must not be requested again. Labels remain provisional, original split/capture-group metadata is unresolved, and the Asian folder has a filename/registered-class conflict plus unsuitable screenshots. The user referenced an earlier `best.pt` training run; its embedded configuration/aggregate metrics were recovered, but per-image assignments were not. It has not supplied an admitted independent evaluation split. The shared user creator also connects the older/new collections under the current conservative grouping policy. Do not repeat the path request or promote this inventory to reviewed/frozen data automatically.

A [59-crop classifier-only diagnostic](qa/classifier-diagnostic-v1/README.md) is now recorded on the frozen training shard: 44 correct top-1, 46 score-rule acceptances including eight wrong labels. It bypasses detection/quality gates and does not satisfy the independent baseline, calibration or live tracking gates.
