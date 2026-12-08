# Runtime weights on another machine

The app's complete runtime asset inventory is [models/runtime-assets.json](../models/runtime-assets.json):eight files,89,407,506 bytes in total (about89.4MB). It records exact paths, sizes and SHA256 checksums. JSON settings use canonical content hashing so Windows/Linux line endings do not cause false failures. Paths are relative to the checkout; no training photos, original user folders, CUDA cache or `.env` copy is required.

| Profile/component | Files |
|---|---|
| `current` — default | `runs/classify/crabs-yolov8n-2/weights/best.pt`, `crab-annotator/models/yoloe-26m-seg.pt`, `crab-annotator/crab-prompts.npz`, `crab-annotator/config.json` |
| `reviewed` — experimental live v2 | `runs/reviewed-retrain-v1/artifacts/classifier/weights/best.pt`, `runs/reviewed-retrain-v1/artifacts/detector/weights/best.pt` |
| Optional binary verifier | `models/crab-verifier/verifier.ts`, `models/crab-verifier/calibration.json` |

The launcher keeps `current` as its default. Both profiles now enable guarded live v2 in the frontend/backend together; choosing `reviewed` explicitly selects the retrained pair. The original weights remain the default. Neither the optional binary verifier nor the historical partial calibration is enabled automatically. See [current camera behavior](../README.md#run-locally) for the new provisional thresholds, tentative boxes and whole-crop checks. Known non-crab/unknown rejection failures remain documented in [evaluation results](qa/calibration-rejection-v1/README.md); those historical numbers do not evaluate the updated runtime policy.

## Before pushing

```powershell
python scripts/check_runtime_assets.py --git-index
```

This checks the actual working files and staged Git blobs/LFS object IDs, including the original default weights and the new pair. It rejects missing files, truncated files, wrong checksums and unresolved LFS pointers. All eight runtime assets passed against the current index when prepared. Add the new manifest/checker/launcher changes and relevant runtime source changes to your commit as well; pushing an uncommitted working tree does not transfer it.

Intermediate `epoch*.pt`, `last.pt`, optimizer recovery and initializers are not needed to run identification. They were already staged by the user and were left intact. The runtime uses precomputed visual prompts, so CLIP weights, `.part` downloads and encoder segments are not required by these profiles. Existing optional annotation/training assets were not deleted or repackaged. Runtime completeness is distinct from those tools.

The user explicitly requested a push without photos. Dataset/review photos and field-guide JPGs are excluded from the new tree; only the two small application artwork assets remain. Weight loading and identification do not require those photos. Field-guide photo panels will lack their local photographs unless supplied separately.

## On the receiving machine

Pull or clone while connected, then check the files:

```powershell
git pull origin main
python scripts/check_runtime_assets.py
```

The runtime weight files in this inventory currently use ordinary Git blobs. The repository also contains unrelated LFS assets. If a required asset is ever converted to LFS or a checker reports a pointer, install Git LFS and run `git lfs pull` while connected. Do not attempt to load pointer text as a model. The checker never downloads or repairs weights automatically.

Install Python/Node dependencies once using [README setup](../README.md#run-locally). The Windows launcher recognizes `.venv-training`, `.venv` and `.venv-annotation`, preferring the training environment when present. A compatible CUDA PyTorch/driver is needed for GPU execution; CPU execution is supported. Dependency installation/downloads and drivers are separate from bundling weight files. A fully disconnected new machine must receive the appropriate dependency installers/wheels and Node modules beforehand; this change is not a universal offline installer.

Verify model execution without external Python sockets/DNS:

```powershell
.venv\Scripts\python.exe scripts/check_runtime_assets.py --load
```

Use `.venv-training\Scripts\python.exe` instead if that is the installed environment. This runs synthetic CPU forwards for both classifiers/detectors and the optional verifier. It tests execution, not identification accuracy.

Start the default profile:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

Or explicitly trial the retrained pair:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start.ps1 -Profile reviewed -Device auto
```

`-Device cpu` forces CPU; `-Device 0` requests the first CUDA GPU. Auto selects CUDA only when PyTorch reports it available. The launcher validates the chosen profile before loading, sets process-only paths/flags and restores environment variables when it exits. It uses ports8000/5173 and refuses existing listeners. Open http://127.0.0.1:5173. No retraining or dataset download is required. Once setup and model transfer are complete, these inference profiles work offline.

Rollback: stop the app and launch `-Profile current`. The original weights and settings have not been overwritten.

## Verification performed

[Fresh-copy report](qa/runtime-bundle-v1/verification.json) and [model-load log](qa/runtime-bundle-v1/fresh-checkout.log): copied runtime code and all eight assets into a separate temporary checkout-shaped directory, with no original `.env`, training data or original weight locations. Both profiles and the binary verifier completed CPU synthetic forwards with external Python sockets/DNS blocked. Dependencies came from the existing installed environment; this was not a new Windows/CUDA installation or a full remote clone. Git index checks separately confirmed that the required weights match the staged contents.
