# Shellfie

A Philippine crab identification assistant with local photo processing. **The repo includes the YOLOE-26m crab detector, its visual prompts, and the existing YOLOv8 species classifier.** Identification works offline after dependency setup and needs neither training photos nor retraining. The bundled classifier is experimental.

Current reviewed dataset preparation and training gates: [dataset resume](docs/qa/training-dataset-v1/README.md).

For transferring the app to another machine, see [runtime weights and fresh-pull checks](docs/runtime-models.md). Run `python scripts/check_runtime_assets.py` after pulling. Both the original profile and the retrained experimental pair are included; no dataset download or retraining is required.

## Run locally

Requires Python 3.11+ (3.12 recommended) and Node 24+.

After the one-time dependency setup below, run this command on Windows:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

The launcher starts both servers from the installed dependencies and verifies that the bundled models loaded. It works with the internet disconnected. Stop any previously running app first. Open http://127.0.0.1:5173 after the script confirms the models loaded.

Both launcher profiles now use guarded live v2. The default remains `current` with the original weights; no model replacement is required for the camera fixes. To explicitly try the retrained detector/classifier, use `powershell -ExecutionPolicy Bypass -File scripts/start.ps1 -Profile reviewed -Device auto`. Both profiles are experimental. Auto uses CUDA when available and otherwise CPU. Dependencies must already be installed for disconnected use.

### Gemini second opinion

In the Git-ignored `.env.gemini` at the project root, set `GEMINI_API_KEY` to your Google AI Studio key and `LIVE_GEMINI_ENABLED=true`. If the file is missing, create it with those two settings. Keep the key server-side. The default model is `gemini-4-hydrogen`, which uses Google's low thinking setting for crop checks.

Stop the existing app and start the reviewed Live v2 profile:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start.ps1 -Profile reviewed -Device cpu
```

Open Live crab identification and select **Gemini second opinion** to allow sending selected crab crops to Google for that camera session. Local detection and tracking continue while Gemini checks the crop. A matching second opinion can name an uncertain track and appears as **Gemini-assisted**. The camera starts with cloud checks off each time it opens.

For one-time dependency setup and manual startup:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -c requirements-dev.lock -e ".[test,training]"
Copy-Item .env.example .env
.venv\Scripts\python -m uvicorn backend.main:app --reload
```

In another terminal:

```powershell
npm ci
npm run dev
```

Open **http://127.0.0.1:5173**. The API schema is at **http://127.0.0.1:8000/openapi.json**. Vite proxies `/api` to FastAPI. Use one hostname consistently for session cookies. Linux/macOS use `.venv/bin/python` and `cp` instead.

For a classroom demo, use **Take a photo** or **Upload photo** from the field guide, then select **Identify crab**. Switch between the model's suggestions to compare them with your photo. The result is available under **My observations**.

Select **Live camera** in the field guide to check crabs across sampled frames.
Live tracking uses Ultralytics ByteTrack with separate, temporary state for each camera session.
Low-score proposals stay internal for track recovery. Tracks can start at 0.45 detector confidence (previously 0.70), but a public box still requires crop verification and acceptable image quality. An uncertain box without an independent verifier says **Possible crab**, never a species name or confirmed crab claim.
Missing boxes are hidden immediately. Returning tracks need fresh species evidence. A current detector score below 0.60 clears any previous name; scores below 0.45 cannot display a box.
Camera checks run sequentially, requesting the next frame as soon as processing finishes; actual speed depends on inference latency.
Tracking state expires after 30 seconds without frames. The training/ML extras include `lap`,
the assignment solver required by ByteTrack.
Species names require at least three matching fresh classification updates, with no additional time buffer by default. During the buffer, tentative boxes remain visible and the camera asks you to hold steady. Classification continues gathering evidence; elapsed time alone cannot reveal a cached name. Weak, contradictory, lost or invalid evidence restarts the buffer. Set `LIVE_BUFFER_SECONDS` in `.env` to change the duration (default 0.0; positive values enable a time requirement), then restart the backend. The provisional score/margin rules are 0.80/0.20, with a stricter 0.95/0.35 rule for Asian shore crab. These scores are not calibrated probabilities; confidently wrong predictions remain possible. The rules are configurable through `LIVE_SPECIES_*` and `LIVE_ASIAN_SHORE_*` in `.env.example`.
For rectangular crops, one classifier batch compares the native crop with an aspect-preserving padded view of the whole crab. Disagreement yields **Possible crab** or **Unsure**, with no name; two crop views count as only one frame. This preserves a check of shell edges and legs, but does not train new features or prove multi-angle accuracy.
The live preview shows a separate decreasing buffer bar and seconds remaining for each crab below the camera message. Progress follows fresh server evidence, pauses if updates stop, and restarts with a new stable evidence period. At zero it waits for the server's species decision; it never reveals a name using a browser timer alone.
Live v2 removes the 100 ms browser sharpness burst and uses one detector pass per call, instead of automatically rerunning every empty frame or rejected crop at higher resolution. The browser's sharper-frame retry selects 960px detection; ordinary frames use 640px. Between scheduled classifications it can reuse crop verification for less than 750 ms, only on strong overlapping detections; every frame still runs the full-frame detector, and every classification update requires fresh crop verification. This reduces redundant calls, not a measured FPS guarantee.
After two missed checks, it tries a sharper frame if the camera can provide one.
Live frames do not create observations. Use the separate **Take a photo** mode
to start a saved identification from the camera.

Development startup automatically loads the bundled models, including when an older `.env` leaves `EXPERIMENTAL_CLASSIFIER` blank. The launcher selects CUDA for live detection/classification when available and otherwise CPU. For manual startup, set both `LIVE_PIPELINE_V2=true` and `VITE_LIVE_PIPELINE_V2=true` and restart both servers; an old `.env` with false flags still uses the legacy camera path. To disable predictions, set `USE_BUNDLED_CLASSIFIER=false` and clear `EXPERIMENTAL_CLASSIFIER`. Set `MODEL_MANIFEST` to use an approved local bundle when `EXPERIMENTAL_CLASSIFIER` is blank. Production requires an approved bundle.

The camera guards have not been validated on the reported 13 live trials. Improving learned mud-crab, mangrove-land-crab and partially obscured three-spot recognition still requires reviewed multi-angle examples, non-crab/unknown examples, and independent evaluation across all eight species. No training photos or recorded camera trials are present in this checkout, so no retraining or accuracy claim accompanies these runtime changes.

Alternatively: `docker compose up --build`, then open **http://localhost:8080**. This Compose configuration is a local development deployment with PostgreSQL and hourly cleanup; it is not configured for public exposure.

## What works

### Offline crab detection

Every prediction checks the sanitized photo on the machine running Shellfie. The detector proposes up to five subjects and checks each crop again before passing it to the species classifier. The observation view lets you select individual crabs in a multi-crab photo. Failed detection, failed photo-quality checks, and uncertain species results return zero species candidates for that subject. Missing model files produce a startup error. Restore them from the checkout to start the app.

The second pass uses a provisional detector score of 0.10 for crop verification (the initial photo proposal threshold remains 0.26). This lower threshold admits the reported crab photo in a local replay; previous shrimp rejection results must be re-evaluated under this policy. It can still reject real crabs and accept lookalikes. Measure crab recall, false positives on non-crab photos, and per-subject results on independently labeled photos before changing or releasing the model. Saved guesses from older validation policies have their species scores hidden. Uploads follow the existing retention and deletion rules.

### Existing features

- Responsive photo upload/camera selection, field guide, private observation history, corrections, and reviewer queues.
- Server-side content decoding, size/pixel bounds, approximate image-quality checks, EXIF removal, private sanitized image storage, and optional ClamAV scanning.
- Cookie sessions, CSRF validation, origin checks, reviewer-key authorization, bounded inference concurrency, and rate limits.
- Species knowledge separated from inference, source citations, explicit unknown safety fields, and provisional review dates.
- Optional checksummed ONNX bundles with temperature scaling, energy rejection, confidence/margin thresholds, and quality-based abstention.
- Reviewed dataset metadata intake, audited review decisions, leakage-resistant split tooling, and an offline baseline training/export command.

All species illustrations are generic drawings, not diagnostic photographs. English names are provisional; Tagalog/Cebuano names are deliberately absent until region-specific evidence is reviewed. No species-level food-safety certification is made.

## Tests

```powershell
.venv\Scripts\python -m pytest --cov=backend --cov-report=term-missing
npm test
npm run build
```

`python scripts/smoke.py` additionally starts temporary local API/frontend processes, verifies the real HTTP upload/history/delete flow through the frontend proxy, and stops those processes. Ports 8000 and 5173 must be free. The Python constraint file targets Python 3.12 across platforms; optional ML/training dependencies need a separate environment lock after hardware selection.

With Shellfie running, run `.venv-annotation\Scripts\python.exe scripts/qa_species.py` to replay the 14 labeled regression photos through the web proxy. The runner checks each source image's SHA-256, reports the result and latency per photo, and deletes the test observations after reading them. Pass `--require-pass` to fail the run if any case fails. Use these known examples for regression checks and reserve a separate labeled set for release evaluation.

To evaluate a separate crab verifier, train on labeled detector crops with
`python -m ml.train_crab_verifier TRAIN.jsonl VALIDATION.jsonl PRETRAINED.pth OUTPUT_DIR`
in the CUDA environment. Use the QA manifest format with local photo paths and
`expected: "non-crab"` for negatives. Use a MobileNetV3 Small ImageNet checkpoint
for initialization. To include manually boxed crabs, pass `--positive-boxes`
with the directory of YOLO labels keyed by the training photo's SHA-256.
In an isolated development API, set
`EXPERIMENTAL_CRAB_VERIFIER` to the exported `verifier.ts` and
`CRAB_VERIFIER_THRESHOLD` to the value from `calibration.json`. Run the same
held-out photos with and without the verifier and compare false crab labels,
missed crab labels, species accuracy, and latency.

To see where automatic predictions stop, run
`python -m scripts.qa_detection_stages MANIFEST.jsonl --output REPORT_DIR`
with the configured detector, verifier, and classifier. The runner uses a
temporary database and writes per-photo decisions plus a stage summary. The
proposal count is an image-level measurement. It does not measure box overlap
or count every crab in a multi-crab scene.

## Reviewer access

Set `ADMIN_API_KEY` to a randomly generated secret in `.env` and restart the API. Open **Reviewer workspace** in the footer. The browser holds the key only in component memory, never local storage. This single-reviewer credential is for the MVP; replace it with individual OIDC identities/MFA before a multi-reviewer production launch.

Dataset registration uses `POST /api/admin/dataset` with `X-Admin-Key` and the session CSRF token. See OpenAPI for the typed request. This endpoint records metadata; it does not download arbitrary URLs or grant reuse rights. Reviewer acceptance does not assign a split or promote feedback into training.

## Retention

Images become inaccessible after 24 hours; prediction history expires after 30 days. Run `python -m backend.cleanup` hourly to physically remove expired records and images. Compose includes this worker. Explicit observation deletion also deletes its image and feedback. No user photos enter training. Local standalone development requires scheduling cleanup yourself.

## Model development

See [local crab annotation](crab-annotator/README.md) for GPU-assisted bounding-box drafts and the optional crab detector that runs before the bundled species classifier.

1. Obtain licensed, expert-reviewed photographs and create a provenance JSONL manifest as described in [the production plan](docs/production-plan.md).
2. `python -m ml.split curated.jsonl split.jsonl` creates grouped splits. Freeze and audit these assignments; ensure all classes occur in train/validation/calibration/test.
3. Install optional training dependencies: `pip install -e ".[training]"`.
4. `python -m ml.train split.jsonl path/to/images models/candidate --epochs 10` trains the legacy EfficientNet-B0 classifier. For the planned detector, add expert-reviewed normalized `bbox_xywh` values to each manifest row and run `python -m ml.train_yolov8 split.jsonl path/to/images models/yolov8-candidate --epochs 50`. This downloads pretrained weights; review their provenance, terms, and Ultralytics licensing before deployment.
5. Tune abstention on a separate policy-development set containing unknown species. Evaluate against sealed test and OOD sets, verify PyTorch/ONNX parity, and obtain expert sign-off. The candidate's placeholder rejection thresholds intentionally reject everything and `approved_for_release` is false.
6. After completing those gates, put the approved bundle path in `MODEL_MANIFEST` and install `.[ml]`. The API validates labels, checksum, approval marker, and output shape at startup.

### YOLOv8 preparation checklist

#### Image classification without bounding boxes

For an experimental whole-image species classifier, use the class folders in `Crabs`:

```powershell
.venv-training\Scripts\python -m ml.train_classification Crabs data/crabs-classification --prepare-only
.venv-training\Scripts\python -m ml.train_classification Crabs data/crabs-classification --reuse-data --epochs 30 --batch 32
```

Preparation decodes images, removes exact duplicates, excludes conflicting duplicate labels,
and keeps connected perceptual near-duplicates together across deterministic 70/15/15 splits.
It copies normalized JPEGs into `data/crabs-classification`; source photos and annotations remain intact.
Inspect `preparation-report.json` and the frozen `split.jsonl` there. Folder names are provisional labels;
source/photographer grouping and rights still require review. Test images stay out of training validation.
Training uses `yolov8n-cls.pt`, 224-pixel inputs, GPU 0, and zero loader workers on Windows.
Weights and metrics appear under `runs/classify/crabs-yolov8n` (or a numbered directory on later runs).
Use `weights/best.pt` for experimental predictions with the Ultralytics classification API.
This classifier is not a release-approved API bundle; app integration needs matching preprocessing
and output handling, species registration, evaluation, and rejection calibration.

For local app testing with the trained classifier, set this in `.env` and restart the backend:

```dotenv
EXPERIMENTAL_CLASSIFIER=runs/classify/crabs-yolov8n-2/weights/best.pt
```

The backend uses Ultralytics' native classification preprocessing on CPU and returns its
probabilities directly. It registers provisional catalog entries for all eight model classes
and labels predictions experimental. Confidence 0.70 and margin 0.15 are provisional abstention
thresholds; unknown-species rejection is not calibrated. This path is refused in production
and does not change the approval requirements for ONNX bundles. Clear this setting to use
`MODEL_MANIFEST`, or also set `USE_BUNDLED_CLASSIFIER=false` for no-model behavior. Install `.[training]` in the backend environment
when enabling this checkpoint path.

#### Windows RTX 5060 training setup

The existing `.venv-training` is verified on the RTX5060: Python3.12.10,
PyTorch2.7.1+cu128, torchvision0.22.1+cu128 and Ultralytics8.4.227.
CUDA NMS, detector FP32/AMP and classifier AMP optimizer smoke checks pass.
All72 installed dependency pins match `requirements-training.lock`.
[Environment guide and post-review steps](docs/training-environment.md),
[measured report](docs/qa/training-environment-v1/report.json).

Recheck without reinstalling packages or starting training:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup-training.ps1 -CheckOnly
```

To recreate or repair the isolated environment, run the same script without
`-CheckOnly`. It installs the locked dependencies and project training/test extras,
then verifies them; the lock file is preserved. `uv` is needed only if the training
environment is missing. VSCode selects `.venv-training/Scripts/python.exe`.
The report defaults to `.cache/training-check.json`; pass `-Report PATH` for a
separate snapshot. The smoke checks use synthetic tensors and save no weights.

The machine environment is ready; expanded-collection training still depends on
completed human review, admitted samples and frozen independent grouped splits.
Keep reviewed species crops separate from the intended single-class crab detector
export. The legacy folder-classifier/species-detector examples elsewhere are not
the final exports for this reviewed pipeline. Existing `best.pt` is unchanged.

Initial settings to benchmark after review: detector640px/batch8 (reduce to4 on
OOM), classifier224px/batch16, device0 and workers0 on Windows. Real-data memory
fit and throughput remain unmeasured. Approximately16.2GiB disk space was free at
verification; allow space for dataset exports and checkpoints. ONNX Runtime here
uses CPU; CUDA PyTorch training does not require GPU ONNX Runtime or TensorRT.

Before a detector can be approved:

- Annotate every crab with a bounding box in normalized `x_center, y_center, width, height` format; annotate multi-crab images separately.
- Keep observation, photographer, exact-image, near-duplicate, geographic, and temporal groups together across splits.
- Preserve a sealed test set and separate unknown taxa/non-crab set; do not use user uploads as training data.
- Evaluate detection mAP/IoU as well as species top-1/top-3 accuracy after cropping detections, accepted-prediction accuracy, coverage, no-crab rejection, and false detections.
- Tune confidence and IoU thresholds on policy-development data only. The generated manifest is deliberately unapproved.
- Verify PyTorch/ONNX parity, CPU latency, memory use, licensing, model checksum, expert review, and production rollback.

The detector path currently expects the Ultralytics ONNX output shape `[1, 4 + class_count, detection_count]` with `xywh` box coordinates in the model input pixel space. It intentionally does not claim accuracy or perform release approval.

The approval marker is an operator assertion, not a cryptographic approval system. Production must control bundle write access and preserve evaluation artifacts. The optional GPU training/export path has no real dataset bundled and must be validated on your training machine. Never enable a candidate just to make the UI show predictions.

## Deployment boundary

`APP_ENV=production` refuses startup without a model bundle, HTTPS origins, a 32-character reviewer key, and a ClamAV host. Before public deployment, also complete TLS/ingress configuration, decoder process isolation, schema migrations, per-reviewer identity, distributed rate limiting, backups/deletion verification, accessibility/mobile browser QA, real model evaluation, and species expert review. These are tracked in [the implementation-ready production plan](docs/production-plan.md).

No external site was published, no photos were downloaded for training, and no model accuracy is claimed.
