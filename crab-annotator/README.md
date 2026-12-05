# Local crab annotation

Run these commands from the KuhGungGeng repository root.

## Run the browser prototype from a fresh clone

The prototype uses the bundled `crab-annotator/models/yoloe-26m-seg.pt` checkpoint and `crab-prompts.npz` to initialize YOLOE. Species classification uses `runs/classify/crabs-yolov8n-2/weights/best.pt`. The prompt file stores numeric embeddings and model metadata, so the prototype can run without a photo dataset. Ultralytics downloads the YOLOE checkpoint on startup if it is missing. [Official YOLOE weights](https://github.com/ultralytics/assets/releases/download/v8.4.0/yoloe-26m-seg.pt)

Install Python 3.11 and Node.js 24 or later. On Windows with a compatible NVIDIA GPU, create the annotation environment below and then install the app dependencies and start the API.

```powershell
.\.venv-annotation\Scripts\python.exe -m pip install -e .
.\.venv-annotation\Scripts\python.exe -m uvicorn ml.crab_preview:create_preview_app --factory --host 127.0.0.1 --port 8000
```

For a CPU-only environment, create the same virtual environment and install `pip install -e ".[training]" "ultralytics>=8.4.227,<9"` using its Python interpreter. The prototype automatically uses the CPU when CUDA is unavailable.

In another terminal, install and start the frontend.

```powershell
npm ci
npm run dev -- --port 3000 --strictPort
```

Open `http://localhost:3000` and upload a photo. This preview factory checks for crab presence with local YOLOE. The standard API uses its configured crab-only vision connector. The separate YOLOv8 crab detector below still needs to be trained.

## Set up Windows

Use Python 3.11 and a CUDA-compatible NVIDIA driver. This project uses the CUDA 12.8 Windows wheels for the RTX 5060. [PyTorch installation commands](https://pytorch.org/get-started/previous-versions/)

```powershell
py -3.11 -m venv .venv-annotation
.\.venv-annotation\Scripts\python.exe -m pip install -r crab-annotator/requirements.txt
nvidia-smi
.\.venv-annotation\Scripts\python.exe -c "import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_name(0)); print(torch.ones(1, device='cuda'))"
```

Set `device` to `"cpu"` to run detection on the CPU.

## Propose boxes before training

Set `dataset_dir` to your local photo folder. The default reads `Crab  Pictures`. Generated files go under `crab-annotator/output`.

```powershell
.\.venv-annotation\Scripts\python.exe -m ml.annotate_crabs --propose
```

YOLOE uses the bundled prompt embeddings by default. To define custom visual examples, use a separate config directory with `proposal-references.json` and update its image paths and normalized boxes for your dataset. The GPU preview samples two images per folder and writes to `crab-annotator/output/proposals/preview`. Each draft has a JPEG preview, pixel-coordinate JSON, and a `.draft.txt` file with normalized YOLO boxes. Check each draft for missed crabs, false positives, duplicates, and loose crops. Use `review.csv` to find images with no boxes, which also need review. [Ultralytics YOLOE visual prompts](https://docs.ultralytics.com/models/yoloe/#predict-usage)

After reviewing the sample, add `--all` to generate proposals for the entire dataset under `output/proposals/full`. Review and correct them before training. Record one box per visible crab. Include confirmed no-crab photos, especially human-only uploads representative of the failure, as background examples. Keep related photos in the same split and put the prompt reference photos in the training split. Use separate validation and test groups that contain both crab and no-crab photos.

## Train the single-class detector

Export the reviewed dataset in Ultralytics YOLO format. Use one class named `crab` at index `0`, matching image and label stems, and an empty label file for each verified background photo. Coordinates in the drafts follow the stored pixel orientation. If a source image has EXIF orientation, export its training copy in the same orientation as the annotation preview. The dataset YAML should point to the train, validation, and test image directories.

```yaml
# data/crab-detection/data.yaml
train: images/train
val: images/val
test: images/test
names:
  0: crab
```

```powershell
.\.venv-annotation\Scripts\yolo.exe detect train model=yolov8n.pt data=data/crab-detection/data.yaml epochs=50 imgsz=640 device=0 batch=8 workers=0
```

Measure false positives on human-only images and missed detections on crab images. Choose the confidence threshold using the validation split and check it on the held-out test split. Copy the evaluated run's `best.pt` to `crab-annotator/models/crab.pt`, or set `model_path` in `config.json`.

## Review the trained detector

```powershell
.\.venv-annotation\Scripts\python.exe -m ml.annotate_crabs
```

This samples two images from each top-level folder and writes JSON and annotated JPEGs to `crab-annotator/output/preview`. Review missed animals, false detections, duplicate boxes, and species predictions in the JSON before starting the full run.

```powershell
.\.venv-annotation\Scripts\python.exe -m ml.annotate_crabs --all
```

The full run writes to `crab-annotator/output/full`. Each image gets a record even when it has no detections. Records contain the dataset-relative path and original pixel dimensions. Each detection has an object ID, an `[left, top, right, bottom]` box, localization confidence and, with segmentation weights, a polygon. Object IDs are reproducible for identical detections and may change when inference settings or weights change.

The existing experimental species classifier runs on each detected crop. Accepted predictions reference the project's species IDs. Abstentions include candidate scores and leave `species_id` empty. Folder names apply at the image level. The sidecars store localization and new crop predictions independently of existing classifications.

To try the evaluated detector in the development app, set `EXPERIMENTAL_CRAB_DETECTOR=crab-annotator/models/crab.pt` and set `CRAB_DETECTION_CONFIDENCE` to the validated threshold in the repository's `.env`. The app returns no species candidates when the detector finds no crab above that threshold. When it finds crabs, it sends the highest-scoring detection crop to the existing species classifier.

For repository handoff, keep the source code, configuration, requirements, prompt embeddings, and the two bundled checkpoints. Store training photos and reviewed labels separately. Git ignores the local photo folder, generated output, additional checkpoints, virtual environments, and databases.
