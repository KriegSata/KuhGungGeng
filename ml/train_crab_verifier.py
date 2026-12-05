"""Train a local MobileNet crab verifier on detector crops and tune on validation crops."""
import argparse
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from PIL import Image, ImageOps
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset
from torchvision.models import mobilenet_v3_small

from backend.crab_guard import CONFIG, LocalCrabDetector, _boxes, verified_crops
from backend.crab_verifier import verifier_input
from backend.config import Settings
from backend.images import sanitize


def crop_data(manifest, detector, confidence, destination, positive_boxes=None):
    rows = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    images, labels, sources = [], [], []
    settings = Settings(_env_file=None, use_bundled_classifier=False)
    destination.mkdir(parents=True, exist_ok=True)
    for row in rows:
        data = (manifest.parent / row["photo"]).read_bytes()
        if sha256(data).hexdigest() != row["sha256"]:
            raise ValueError(f"Photo checksum changed for {row['label']}")
        positive = row["expected"] != "non-crab"
        with Image.open(BytesIO(data)) as original:
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail((1400, 1400))
            stream = BytesIO()
            image.save(stream, "JPEG", quality=94)
        temporary = destination / "input.jpg"
        sanitize(stream.getvalue(), temporary, settings)
        crops = list(verified_crops(detector, temporary, confidence))
        temporary.unlink()
        if positive:
            crops = crops[:1]
        if positive and positive_boxes is not None:
            annotation = positive_boxes / f"{row['sha256']}.txt"
            if annotation.exists() and annotation.stat().st_size:
                _, x, y, w, h = map(float, annotation.read_text().split())
                box = ((x - w / 2) * image.width, (y - h / 2) * image.height,
                       (x + w / 2) * image.width, (y + h / 2) * image.height)
                crops.append((None, image.crop(box)))
        elif not positive and positive_boxes is not None and row.get("hard_negative") and not crops:
            proposals = _boxes(detector, image, confidence)
            if proposals:
                crops.append((None, image.crop(proposals[0][1])))
        for index, (_, crop) in enumerate(crops[:2]):
            crop.save(destination / f"{row['sha256']}-{index}-{int(positive)}.jpg")
            images.append(verifier_input(crop))
            labels.append(float(positive))
            sources.append(row["source"])
    if not labels or min(labels) == max(labels):
        raise ValueError(f"Both crop classes are required in {manifest}")
    return torch.stack(images), torch.tensor(labels), sources


def operating_point(scores, labels):
    # Keep at least 95% of positive validation crops already admitted by the detector.
    positive = scores[labels == 1]
    negative = scores[labels == 0]
    upper = max(1e-6, positive.sort().values[int(len(positive) * .05)].item() - 1e-6)
    rejected = negative[negative < upper]
    lower = rejected.max().item() if len(rejected) else 0
    threshold = max(1e-6, (lower + upper) / 2)
    return threshold, int((positive >= threshold).sum()), int((negative < threshold).sum())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("train", type=Path)
    parser.add_argument("validation", type=Path)
    parser.add_argument("pretrained", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--positive-boxes", type=Path, help="Optional YOLO labels keyed by training image SHA-256")
    args = parser.parse_args()
    torch.manual_seed(42)
    torch.set_float32_matmul_precision("high")
    args.output.mkdir(parents=True, exist_ok=True)
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    detector = LocalCrabDetector(config)
    train_x, train_y, train_sources = crop_data(args.train, detector, config["proposal_confidence"],
                                               args.output / "train-crops", args.positive_boxes)
    valid_x, valid_y, valid_sources = crop_data(args.validation, detector, config["proposal_confidence"], args.output / "validation-crops")
    if set(train_sources) & set(valid_sources):
        raise ValueError("An observation appears in both training and validation")
    print("Crops train/validation (crab/non-crab)", [(int(y.sum()), int((1-y).sum())) for y in (train_y, valid_y)], flush=True)

    model = mobilenet_v3_small()
    model.load_state_dict(torch.load(args.pretrained, map_location="cpu", weights_only=True))
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, 1)
    normalization = nn.BatchNorm2d(3, affine=False)
    normalization.running_mean.copy_(torch.tensor([.485, .456, .406]))
    normalization.running_var.copy_(torch.tensor([.229, .224, .225]).square())
    normalization.eval()
    network = nn.Sequential(normalization, model).cuda()
    loss = nn.BCEWithLogitsLoss(pos_weight=((1 - train_y).sum() / train_y.sum()).cuda())
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.00035)
    loader = DataLoader(TensorDataset(train_x, train_y), batch_size=16, shuffle=True)
    best_key = (-1, -1.0)
    for epoch in range(1, 13):
        model.train()
        for batch, labels in loader:
            batch = batch.cuda()
            if torch.rand(()) < .5:
                batch = batch.flip(-1)
            optimizer.zero_grad()
            loss(network(batch).flatten(), labels.cuda()).backward()
            optimizer.step()
        model.eval()
        with torch.inference_mode():
            scores = torch.cat([network(batch.cuda()).flatten().sigmoid().cpu() for batch in valid_x.split(16)])
            threshold, kept, rejected = operating_point(scores, valid_y)
            separation = ((scores[valid_y == 1, None] > scores[valid_y == 0]).float().mean().item())
        print(f"Epoch {epoch}: threshold {threshold:.4f}, kept {kept} positives, rejected {rejected} negatives", flush=True)
        if (rejected, separation) > best_key:
            best_key = rejected, separation
            exported = torch.jit.trace(deepcopy(network).cpu().eval(), torch.zeros(1, 3, 160, 160))
            exported.save(str(args.output / "verifier.ts"))
            (args.output / "calibration.json").write_text(json.dumps({
                "epoch": epoch, "threshold": threshold, "positive_kept": kept, "negative_rejected": rejected,
                "training_positive": int(train_y.sum()), "training_negative": int((1-train_y).sum()),
                "validation_positive": int(valid_y.sum()), "validation_negative": int((1-valid_y).sum()),
            }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
