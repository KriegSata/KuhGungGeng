"""Export crab localizations and previews from trained Ultralytics weights."""

import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from math import ceil, floor
import os
from pathlib import Path
import random
import sys


CONFIG = Path(__file__).resolve().parents[1] / "crab-annotator" / "config.json"
EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


def image_paths(dataset, sample_per_folder):
    folders = defaultdict(list)
    for path in sorted(dataset.rglob("*")):
        if path.is_file() and path.suffix.lower() in EXTENSIONS:
            relative = path.relative_to(dataset)
            folder = relative.parts[0] if len(relative.parts) > 1 else ""
            folders[folder].append(path)
    if sample_per_folder is None:
        return [path for group in folders.values() for path in group]
    sampler = random.Random(42)
    return [
        path for group in folders.values()
        for path in sorted(sampler.sample(group, min(sample_per_folder, len(group))))
    ]


def prepare_proposer(config_path, dataset, device):
    import numpy as np
    from PIL import Image
    from ultralytics import YOLOE, settings

    models = config_path.parent / "models"
    checkpoint = models / "yoloe-26m-seg.pt"
    if not checkpoint.is_file():
        raise FileNotFoundError(f"Local YOLOE checkpoint is missing: {checkpoint}")
    settings.update({"weights_dir": str(models)})
    references = json.loads((config_path.parent / "proposal-references.json").read_text(encoding="utf-8"))
    if not references:
        raise ValueError("At least one crab reference image and box are required")
    tile_size = 320
    board = Image.new("RGB", (3 * tile_size, ceil(len(references) / 3) * tile_size), (114, 114, 114))
    boxes = []
    for index, reference in enumerate(references):
        with Image.open(dataset / reference["image"]) as source:
            image = source.convert("RGB")
        image.thumbnail((tile_size - 12, tile_size - 12))
        left = (index % 3) * tile_size + (tile_size - image.width) // 2
        top = (index // 3) * tile_size + (tile_size - image.height) // 2
        board.paste(image, (left, top))
        x1, y1, x2, y2 = reference["bbox_xyxy"]
        boxes.append([left + x1 * image.width, top + y1 * image.height,
                      left + x2 * image.width, top + y2 * image.height])

    detector = YOLOE(str(checkpoint))
    prompts = {"bboxes": np.array(boxes, dtype="float32"), "cls": np.arange(len(boxes))}
    # Extract the embeddings once and reuse them for the rest of the run.
    detector.predict(source=board, refer_image=board, visual_prompts=prompts,
                     imgsz=960, device=device, conf=0.9, verbose=False)
    return detector


def load_proposer(config_path):
    checkpoint = config_path.parent / "models" / "yoloe-26m-seg.pt"
    prompts = config_path.parent / "crab-prompts.npz"
    for asset in (checkpoint, prompts):
        if not asset.is_file():
            raise FileNotFoundError(f"Bundled crab detection asset is missing: {asset}")

    from ultralytics import YOLOE

    detector = YOLOE(str(checkpoint))
    detector.load_prompt_embeddings(prompts)
    return detector


def annotate_image(path, dataset, output, detector, classifier, classes, config, proposal):
    from PIL import Image

    # Decode without applying EXIF rotation so coordinates refer to stored pixels.
    try:
        with Image.open(path) as source:
            image = source.convert("RGB")
    except OSError as exc:
        print(f"Could not decode {path.relative_to(dataset)}: {exc}", file=sys.stderr)
        return None
    device = str(config.get("device", "0"))
    precision = {"half": True} if config.get("half_precision", False) and device != "cpu" else {}
    options = dict(
        source=image,
        device=device,
        classes=classes,
        verbose=False,
        **precision,
    )
    if proposal:
        options.update(conf=config.get("proposal_confidence", 0.26), agnostic_nms=True,
                       iou=config.get("proposal_iou", 0.4))
        size = config.get("proposal_image_size", 640)
        result = detector.predict(imgsz=size, **options)[0]
        retry_size = config.get("proposal_retry_image_size", 960)
        if retry_size != size and (result.boxes is None or len(result.boxes) == 0):
            result = detector.predict(imgsz=retry_size, **options)[0]
    else:
        result = detector.predict(imgsz=config.get("image_size", 640), conf=config.get("confidence", 0.35),
                                  iou=config.get("iou", 0.5), **options)[0]
    width, height = image.size
    relative = path.relative_to(dataset)
    objects = []
    if result.boxes is not None:
        boxes = result.boxes.xyxy.cpu().tolist()
        scores = result.boxes.conf.cpu().tolist()
        class_ids = result.boxes.cls.cpu().tolist()
        polygons = result.masks.xy if not proposal and result.masks is not None else None
        for index, (box, score, class_id) in enumerate(zip(boxes, scores, class_ids, strict=True)):
            left, top, right, bottom = box
            left, top = max(0, left), max(0, top)
            right, bottom = min(width, right), min(height, bottom)
            if left >= right or top >= bottom:
                continue
            class_id = int(class_id)
            bbox = [left, top, right, bottom]
            identity = json.dumps([relative.as_posix(), bbox, class_id, index])
            item = {
                "object_id": "crab-" + sha256(identity.encode()).hexdigest()[:20],
                "bbox_xyxy": bbox,
                "localization_confidence": round(score, 6),
                "detector_class_id": 0 if proposal else class_id,
                "detector_label": "crab" if proposal else result.names[class_id],
            }
            if polygons is not None:
                item["polygon_xy"] = polygons[index].tolist()
            if classifier is not None:
                crop_box = (floor(left), floor(top), ceil(right), ceil(bottom))
                prediction = classifier.predict(image.crop(crop_box), quality=[], top_k=3)
                best = prediction["candidates"][0]
                item["classification"] = {
                    "status": prediction["status"],
                    "species_id": best["species_id"] if prediction["status"] == "identified" else None,
                    "candidates": prediction["candidates"],
                }
            objects.append(item)

    record = {
        "image": relative.as_posix(),
        "width": width,
        "height": height,
        "coordinate_system": "original-image pixels; origin top-left",
        "model": Path(detector.ckpt_path).name,
        "annotation_status": "proposal_unreviewed" if proposal else "detected_unreviewed",
        "classifier_version": classifier.version if classifier is not None else None,
        "objects": objects,
    }
    destination = output / relative.parent
    destination.mkdir(parents=True, exist_ok=True)
    # Keep both extensions to distinguish otherwise identical JPEG and PNG names.
    if proposal:
        result.names = dict.fromkeys(result.names, "crab")
    preview = Image.fromarray(result.plot(masks=not proposal)[..., ::-1])
    preview.save(destination / f"{path.name}.annotated.jpg", quality=90)
    (destination / f"{path.name}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    if proposal:
        labels = []
        for item in objects:
            left, top, right, bottom = item["bbox_xyxy"]
            values = ((left + right) / (2 * width), (top + bottom) / (2 * height),
                      (right - left) / width, (bottom - top) / height)
            labels.append("0 " + " ".join(f"{value:.8f}" for value in values) + "\n")
        (destination / f"{path.name}.draft.txt").write_text("".join(labels), encoding="utf-8")
    return len(objects)


def run(args):
    config_path = args.config.resolve()
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    dataset = (config_path.parent / config["dataset_dir"]).resolve()
    weights = (config_path.parent / config["model_path"]).resolve()
    output_base = (config_path.parent / config["output_dir"]).resolve()
    if not dataset.is_dir():
        raise ValueError(f"Dataset folder does not exist: {dataset}")
    if output_base.is_relative_to(dataset):
        raise ValueError("output_dir must be outside dataset_dir")
    if not args.propose and not weights.is_file():
        raise ValueError(f"Trained crab detection or segmentation weights are missing: {weights}")
    if args.propose:
        output_base /= "proposals"
    output = (output_base / ("full" if args.all else "preview")).resolve()
    if output.is_relative_to(dataset):
        raise ValueError("Resolved run output must be outside dataset_dir")
    images = image_paths(dataset, None if args.all else args.sample_per_folder)
    if not images:
        raise ValueError(f"No supported images found in {dataset}")

    os.environ.setdefault("YOLO_CONFIG_DIR", str(config_path.parent / "models" / "ultralytics"))

    import torch
    from ultralytics import YOLO

    device = str(config.get("device", "0"))
    if device != "cpu" and not torch.cuda.is_available():
        raise ValueError("CUDA is unavailable. Check the PyTorch build and NVIDIA driver, or set device to cpu.")
    if args.propose:
        if config_path.with_name("crab-prompts.npz").is_file():
            detector = load_proposer(config_path)
        else:
            detector = prepare_proposer(config_path, dataset, device)
    else:
        detector = YOLO(str(weights))
    if detector.task not in {"detect", "segment"}:
        raise ValueError("Use trained crab detection or instance-segmentation weights.")
    classes = None
    if "crab_class_names" in config and not args.propose:
        names = set(config["crab_class_names"])
        classes = [index for index, name in detector.names.items() if name in names]
        if not names or names != {detector.names[index] for index in classes}:
            raise ValueError("crab_class_names must list one or more exact class names from the detector.")
    elif not args.propose and len(detector.names) != 1:
        raise ValueError("Set crab_class_names in the config to select the crab classes from this model.")

    classifier = None
    if config.get("classifier_path") and not args.propose:
        from backend.classifier import ExperimentalClassifier
        from backend.classifier_catalog import CLASSES

        checkpoint = (config_path.parent / config["classifier_path"]).resolve()
        classifier = ExperimentalClassifier(str(checkpoint), set(CLASSES))

    review_rows = []
    failures = no_boxes = 0
    object_count = 0
    for index, path in enumerate(images, start=1):
        count = annotate_image(path, dataset, output, detector, classifier, classes, config, args.propose)
        if count is None:
            failures += 1
            status = "decode_failed"
        else:
            object_count += count
            no_boxes += count == 0
            status = "boxes_to_review" if count else "no_boxes_to_review"
        review_rows.append((path.relative_to(dataset).as_posix(), count, status))
        if index % 100 == 0:
            print(f"Processed {index}/{len(images)} images", flush=True)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "review.csv").open("w", newline="", encoding="utf-8-sig") as report:
        writer = csv.writer(report)
        writer.writerow(("image", "box_count", "review_status"))
        writer.writerows(review_rows)
    print(f"Processed {len(images) - failures}/{len(images)} images with {object_count} boxes. "
          f"{no_boxes} images without boxes. Output: {output}")
    return int(failures > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--propose", action="store_true",
                        help="Use a visually prompted YOLOE model to propose unreviewed crab boxes.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sample-per-folder", type=int, default=2)
    mode.add_argument("--all", action="store_true", help="Process the entire dataset after reviewing previews.")
    args = parser.parse_args()
    if args.sample_per_folder < 1:
        parser.error("--sample-per-folder must be at least 1")
    try:
        return run(args)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    sys.exit(main())
