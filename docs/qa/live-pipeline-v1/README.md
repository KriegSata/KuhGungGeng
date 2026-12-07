# Live v2 implementation record

Milestones 8-9 have an implemented, opt-in development path. The photo API and legacy live path remain the default. Calibration, motion acceptance and model promotion remain pending.

Core milestone: 11 temporal/session tests and ten pipeline/adapter tests pass. Tests use mock predictions and a CPU-only ByteTrack association check. Four API tests cover ordering, CSRF, failures and ephemeral state. A classifier batch test verifies a single forward pass, full vectors and preserved class order. No real-model forward or GPU benchmark was run for this milestone.

The core schedules a new verified track immediately, collects at least three fresh classifications, then rechecks confirmed tracks every three processed frames or two seconds. Full probability vectors use EMA alpha0.25, provisional confidence0.75/margin0.15. A contradictory/weak prediction hides the old name immediately. Recovery, stale evidence, poor quality and failed verification reset or suppress labels. Cached frames never count as new evidence.

Session state is isolated by owner, camera, server generation, model/class order and policy. Duplicate/out-of-order requests cannot update evidence. The registry has bounded session/track state and never holds its global lock during inference. Overlapping requests for the same camera return busy; other cameras remain usable. Current verified detections alone can be published. Lost/predicted boxes stay internal. Inconclusive-species boxes retain the existing requirement for a separate binary verifier.

The `/api/live-identification-v2` multipart request requires `file`, a nonzero camera `stream_id` UUID, `schema_version=shellfie.live.v2`, increasing integer `sequence` and finite monotonic `capture_ms`. Responses include generation/model/policy identity, decisions, stage timings and batching counts. Duplicate/out-of-order frames return409; busy or unavailable inference returns503. It saves neither photos nor observations. Model calls share the classifier lock across the legacy and v2 paths; registry locks are released before inference.

The camera validates the v2 schema, echoed sequence, bounds, unique track IDs and decision/name consistency. It clears history on server generation changes, uses server decisions immediately and displays Unsure for an eligible inconclusive subject. It adds no browser species vote. Without an independent binary verifier, inconclusive boxes remain hidden, preserving the existing display policy. This configuration therefore cannot yet promise a visible Unsure box for every unknown crab.

## Enable and roll back

The actual `.env` and active checkpoint paths were not changed. To trial locally, set `APP_ENV=development`, `LIVE_PIPELINE_V2=true` and `VITE_LIVE_PIPELINE_V2=true`, then restart the backend and Vite (or rebuild the frontend). Vite flags are build-time settings. The endpoint is unavailable in production. Leave the existing model settings to compare the runtime on the current models first.

To select the experimental pair for a separate local trial, set `EXPERIMENTAL_CLASSIFIER=runs/reviewed-retrain-v1/artifacts/classifier/weights/best.pt` and `EXPERIMENTAL_CRAB_DETECTOR=runs/reviewed-retrain-v1/artifacts/detector/weights/best.pt`. This is a candidate configuration, not release approval. [CPU checkpoint compatibility record](candidate-compatibility.json) verifies task, ordered eight-class names, one detector class `crab`, checkpoint hashes and protected input hashes. It performed no model forward or activation.

`LIVE_CLASSIFIER_DEVICE=cpu` and `LIVE_DETECTOR_DEVICE=cpu` are the defaults; setting both to `0` requests CUDA for the classifier, detector and crop detection rechecks when using the CUDA environment. Legacy photo/v1 calls retain their default device behavior. Device changes reset v2 temporal state. Preprocessing is native verified crops at224px, float32; detection requests640px. No FP16 export or runtime conversion is implemented here.

Other tunable settings are listed in `.env.example`: interval3, EMA0.25, confidence0.75, margin0.15, minimum fresh updates3, high/low/new tracking thresholds0.6/0.1/0.7, buffer10 processed updates. Real time retention separately limits stale state. Invalid threshold ordering fails startup.

Rollback: restore prior model settings if changed, set both v2 flags false, and restart/rebuild. No database migration or dataset change is needed. Restart discards in-memory temporal state. Do not launch retraining again; both candidates have completed.

## Verification and remaining gates

- Focused Python command: `.venv/Scripts/python.exe -m pytest tests/test_live_decisions.py tests/test_live_pipeline.py tests/test_live_api_v2.py tests/test_classifier.py tests/test_retrain_reviewed.py -q` — 36 passed.
- Eight frontend decision/legacy helper tests and one opt-in hook test passed. The hook test verifies route/form metadata, increasing sequence and immediate server confirmation followed by Unsure. `npm run build` passed.
- Full Python suite: 172 passed, one inventory test failed. Ultralytics' global Pillow HEIF fallback attempts to import missing optional `pi_heif` when the inventory test opens its deliberately invalid JPEG. Auto-install stayed disabled; no dependency change was made.
- Full frontend suite before adding the one hook test: 53 passed, four existing `App.test.tsx` failures, matching the earlier handoff record (camera/photo-mode expectations, selected-photo reset, blurry-result replacement camera, photo-tip Retake text). No unrelated UI edits were made.

The contract's real-data accuracy, non-crab/unknown rejection, ID-switch, recovery, latency and fast-motion gates remain **not assessed**. There are no admitted negative/unknown datasets or annotated tracking videos. Six species still lack independent evaluation groups. EMA/threshold defaults are provisional. The overlap reset is a conservative heuristic, not proven identity preservation. Next: exercise the isolated pair on development media, capture end-to-end timings, collect missing evaluation evidence, then calibrate/tune under milestone10. Keep sealed test data out of tuning.

## Offline GPU trial — 2026-12-07

User requires offline runtime. Both candidates were loaded locally in the CUDA environment and exercised through a separate Vite proxy/API, with Python outbound sockets and DNS denied before backend/model imports. Model/package auto-downloads were disabled. The source scan found no external CSS/font imports; UI assets and API calls are local. Reference links require internet only when opened. This verifies the configured machine's local inference path under the socket guard, not fresh-machine offline packaging or a physically disconnected browser test. Future trial server starts also set Ultralytics telemetry sync false.

The trial is serving at **http://127.0.0.1:5174**, API8181. Check `runs/live-trial-v1/state.json` first; existing5173 and8001 processes were left untouched. It uses a separate `runs/live-trial-v1/trial.db` and data directory, process-only candidate/v2/CUDA settings, and no `.env` edits. Do not run the trial again over its saved report. Source: `scripts/live_trial.py`, `scripts/live_trial_server.py`. Stop the owned trial processes gracefully with:

```powershell
.venv-training/Scripts/python.exe scripts/live_trial.py --stop
```

[Measured report](offline-gpu-smoke.json): five warmups plus100 timed real HTTP requests acrossfour repeated validation photos. Roundtrip median44.61ms/p9572.60ms; sequential replay13.74FPS. The browser's separate capture loop is capped around4 requests/second; replay speed is not camera FPS. Nineteen crop classifications and31 classification skips were recorded. Forty-seven responses displayed identified subjects with the expected species. Repeats are not independent accuracy samples.

Two of four photos never started a track: proposals0.58973 and0.59797 were below high0.6/new0.7. Other two proposals were0.89770 and0.84297 and reached correct names. Thresholds were not changed to fit these photos. This is an unresolved recall/initialization limitation, not a detector accuracy estimate. Server stage times use a coarse Windows monotonic clock; roundtrip timing uses a high-resolution clock. Full per-response records, logs and the isolated database stay in the run directory. The API's inherited `dataset_version` string is a legacy field; model hashes and the frozen manifest identify this experiment.

Affected code checks:32 Python tests covering guard/classifier/pipeline/API, two trial guard/data-selection tests, nine frontend live tests and build passed. Following the device-generation and offline-server refinements, all12 pipeline/trial tests passed. No packages installed, originals/frozen files/active checkpoints changed, or calibration/test media used.

Human camera check: open the trial URL, allow camera access and use Live identification. Keep a whole crab in view until its name settles, move it quickly, briefly hide it, and bring it back; also check empty scenes, people/hands and non-crab objects. Record false boxes/names, missing crabs and names carried to another individual. A missed/recovered crab must collect fresh evidence. Without the independent binary verifier, inconclusive boxes stay hidden; checking/Unsure behavior is therefore not a promise to display every unknown crab. Human observations remain pending. Calibration, annotated motion/negative evaluation and release acceptance remain separate.
