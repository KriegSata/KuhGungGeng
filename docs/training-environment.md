# Windows training environment

Verified on this machine on 2026-12-07. The existing `.venv-training` is ready for GPU training once the reviewed datasets and frozen splits are ready. No dataset training was started by this setup.

| Component | Verified value |
|---|---|
| Interpreter | `.venv-training/Scripts/python.exe`, Python 3.12.10 |
| GPU | RTX 5060, 8,151 MiB, compute capability 12.0 / compiled `sm_120` |
| Driver | NVIDIA 596.49 (driver reports CUDA support 13.2) |
| PyTorch runtime | 2.7.1+cu128, CUDA 12.8 |
| torchvision / Ultralytics | 0.22.1+cu128 / 8.4.227 |
| Memory / processors | Approximately 31.6 GiB usable RAM, 16 logical processors |
| Storage at check | Approximately 16.2 GiB free on C:; allow additional space for exports, caches and checkpoints |

The working package versions were retained. All 72 exact pins in [requirements-training.lock](../requirements-training.lock) match the installed environment; `pip check` passes. VS Code already selects the training interpreter. The app's `.venv`, active models, review decisions and frozen splits were preserved.

## Recheck without installing

From the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup-training.ps1 -CheckOnly
```

This performs no pip installation, requires no `uv`, and writes `.cache/training-check.json`. It checks exact dependency versions (including the CUDA build), CUDA NMS, detector FP32 and FP16/AMP backward/optimizer steps, and a classifier FP16/AMP backward/optimizer step. Every smoke step requires finite gradients and an actual parameter update. It uses randomly initialized model YAMLs and synthetic tensors, with no photo access, weight download, model saving or dataset training.

The measured [report](qa/training-environment-v1/report.json) is a snapshot of this machine. The synthetic batch is two 64px images; it does not establish training throughput, real loss convergence or memory fit at 640px. Seven focused tests cover lock matching and rejection of missing packages, CPU Torch builds, unpinned dependencies and local wheel paths.

## Recreate or repair

Only when needed, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup-training.ps1
```

The setup reuses the existing environment or creates `.venv-training`, installs the pinned CUDA Torch wheels, restores the complete locked package list, installs this project with training/test extras, and runs the checks. It preserves the lock file instead of rewriting it from a changed environment. Internet access is required for missing packages; a clean installation has not been repeated because this machine already passes. `uv` is needed only when creating a missing environment. The lock targets Python 3.12; Python 3.12.10 is the verified interpreter here.

The check keeps its Ultralytics, Torch and Matplotlib caches in `.cache/` unless you already set their environment variables. No system driver, global Python, machine power setting or background training job was changed. A separate CUDA toolkit was not installed or used by the checks. PyTorch's CUDA runtime version differs from the driver's maximum supported version; the working CUDA kernels were tested directly.

## After human review

Dataset preparation is now complete for the admitted subset: [v2 dataset/resume](qa/training-dataset-v1/README.md). Six species lack independent holdout coverage;119 flagged photos remain outside the dataset. The machine is ready and [experimental retraining](qa/retraining-v1/README.md) is launched. Full evaluation/model promotion remain data-limited.

Resume [the implementation handoff](crab-ai-implementation-handoff.md). The issued box/species review queue is now complete (feedback v28); admission suitability and crowded-instance completeness holds remain as recorded in the handoff. Resolve suitability and capture/observation grouping, preserve all related and duplicate images in the same split, then freeze and audit independent training/validation/calibration/test assignments. Permission already on file remains valid.

Export only admitted reviewed data. The intended detector is single-class `crab`; species classification uses reviewed crops. The legacy `ml.train_yolov8` species-detector example and provisional folder splits are not the final exports for this pipeline. Preparing these exports and training configurations remains a subsequent milestone.

For the first real runs, use CUDA device0, mixed precision, and Windows data-loader workers0. Starting settings to measure are detector640px/batch8 (reduce to4 on OOM) and classifier224px/batch16. These are initial settings, not verified real-dataset capacity or optimal settings. Increase only after observing VRAM and throughput. Keep candidate outputs in new run directories, preserve `best.pt`, and evaluate before promoting a model.

ONNX and ONNX Runtime import successfully. Runtime providers here are CPU and Azure; GPU ONNX Runtime/TensorRT deployment remains a later optimization task, separate from CUDA PyTorch training. Optional timm/Cleanlab/FiftyOne/SAHI/WBF packages have not been installed merely to prepare this environment.

References: [official PyTorch2.7.1 CUDA12.8 installation pairing](https://pytorch.org/get-started/previous-versions/#v271) and [PyTorch2.7 AMP API](https://docs.pytorch.org/docs/2.7/amp.html). This records the verified versions; it does not recommend upgrading to the latest release during review.
