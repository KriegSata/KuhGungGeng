# Experimental retraining on the reviewed dataset

Current run: `runs/reviewed-retrain-v1/` is **completed**: classifier18 epochs with early stopping, detector40 epochs. Read [status](../../../runs/reviewed-retrain-v1/status.json) before starting or resuming anything. Do not relaunch this completed run. Candidate weights remain separate from active app weights.

The missing independent groups for six species limit evaluation and promotion. They do **not** prevent isolated experimental retraining on all eight training species. The previous blanket training hold was too broad and is superseded by this run. The user asked to continue and use the RTX 5060.

The unchanged frozen v2 dataset supplies 4,939 training images / 5,312 species crops and 118 validation images / 124 crops. Calibration/test images remain outside the training views. All 119 suitability holds, 1,067 user exclusions and 1,146 unreviewed deferred copies remain outside this experiment. The original 59-photo session stays wholly in training.

| Candidate | Initialization | Initial GPU settings | Requested epochs |
|---|---|---|---:|
| Species classifier | Copy of the existing eight-class YOLOv8n classifier | 224px, batch128, FP16 AMP, four loader workers | 30 |
| Single-class crab detector | Official COCO-pretrained YOLOv8n; new single crab head | 640px, automatic batch target85% of available VRAM, FP16 AMP, four workers | 40 |

Tasks run sequentially on CUDA device0. Batch sizing is a starting policy; actual batch, AMP state, peak allocated memory, epoch timing and partial-validation metrics are recorded in status. High memory allocation alone is not proof of good throughput. The plan uses patience10, so a task may stop before its requested epoch count. Windows worker startup and first-epoch scans add overhead; estimate duration from completed epochs rather than a synthetic benchmark.

Training views hard-link checked exports into the run directory. They do not modify originals or regenerate splits. Classification views include all eight class directories in both train/val, with the six unsupported val directories empty. The worker checks actual loader target indices against species folder names before training, preventing a two-class validation folder from being interpreted with the wrong eight-class indices. Classifier augmentation preserves most of the crop (scale0.1), with random erasing disabled.

Detector initialization source: [official Ultralytics YOLOv8n asset](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt). This generic initializer does not already know the crab class. Its downloaded checksum and the copied classifier checksum are saved in `plan.json`.

## Results and limits

Classifier milestone completed: early stopping ended training after18 epochs. On the same124 native validation crops, top-1 correct rose from103 to117; wrong named predictions fell from14 to6 at the unchanged0.70 /0.15 score/margin rule. Framework validation on padded crops was118/124; that is a separate measurement. [Paired comparison](classifier-comparison.json). These are development results for two species,not full eight-species accuracy or sealed evaluation.

Detector milestone completed:40 epochs, batch39, CUDA0/AMP. Selected checkpoint framework validation: precision0.89682, recall0.84116, mAP50=0.91508, mAP50-95=0.63354. These measurements are on the same partial development validation set, not non-crab rejection, tracking or eight-species evaluation. Protected input checksums passed after training. [Candidate metadata compatibility](../live-pipeline-v1/candidate-compatibility.json).

The original detector worker failed after36 completed epochs with a Windows DataLoader worker exit. Recovery preserved optimizer/EMA state in `detector-workers0-recovery/resume.pt`, resumed at epoch37 and completed through40 with workers0. Failure status and redirected resume logs are retained in the run directory. A final-validation callback initially reported41/40; status was corrected against40 unique `results.csv` epoch rows, and callback accounting now caps at trainer epochs. No training epoch was repeated to fix this reporting issue.

The worker writes model candidates under `artifacts/classifier/weights/` and `artifacts/detector/weights/`, including `last.pt` and `best.pt`. Those names belong to this isolated run; the active app checkpoint is not replaced. Here, **best means best on the two-species validation set**, not best across eight species.

After classifier training, the worker evaluates its selected candidate on the same 124 native validation crops used by the saved current-model baseline. Results go to `evaluation/classifier-validation/`; detection/verification/tracking are bypassed, just as in that baseline. The framework's padded-crop validation scores and this native-crop comparison are different measurements and must be identified separately. No calibration/test inference occurs.

Eight-species accuracy, non-crab rejection, unfamiliar-species rejection and fast-motion tracking quality remain unestablished. Reviewed negatives/unknowns and annotated tracking clips remain absent. Cleanlab grouped out-of-fold label auditing has not been run. Candidates remain experimental and are not promoted automatically.

## Monitor and resume

- `status.json`: authoritative worker state, actual CUDA/AMP/batch, completed epochs, checkpoints and errors.
- `stdout.log`, `stderr.log`: trainer output; progress bars may use carriage returns.
- `plan.json`: input checksums, initializers, complete settings and limitations.
- `artifacts/*/results.csv`: per-epoch framework results.
- `artifacts/*/candidate-report.json`: completion metadata and release limitations.
- `evaluation/classifier-validation/summary.json`: comparable partial classifier baseline after that task completes.

Do not launch a duplicate worker while this run is active. The CLI rejects a second start; a failed run needs inspection before an explicit checkpoint resume or a new version. Do not overwrite the frozen dataset or reroll its split. The worker updates the handoff status after each model milestone and on failure/completion.

Preparation command (already completed):

```powershell
.venv-training/Scripts/python.exe -m ml.retrain_reviewed prepare data/curation/crab-training-frozen-v2 data/curation/crab-training-export-v2 runs/classify/crabs-yolov8n-2/weights/best.pt runs/reviewed-retrain-v1
```

The current worker runs `python -u -m ml.retrain_reviewed run runs/reviewed-retrain-v1/plan.json` with output redirected into the run directory. It requires no package/driver changes. Three focused tests cover isolated views, class directories, checksum failures, source checkpoint preservation, sealed-data exclusion and safe status writes; actual CUDA/loader/optimizer execution is verified from the real run.
