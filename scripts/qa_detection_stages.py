"""Trace automatic single-photo predictions in an isolated Shellfie API."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

from backend import crab_guard
from backend.config import Settings
from backend.main import create_app
from scripts.qa_species import evaluate, photograph


def trace_photo(client, inference, case, content):
    box_counts = []
    verification = []
    classifications = []
    original_boxes = crab_guard._boxes
    original_verify = inference.verifier
    original_classify = inference._classify

    def boxes(*args):
        result = original_boxes(*args)
        box_counts.append(len(result))
        return result

    def verify(crop):
        accepted = original_verify(crop)
        verification.append(accepted)
        return accepted

    def classify(*args):
        result = original_classify(*args)
        classifications.append(result["reason"] or "named")
        return result

    with (patch.object(crab_guard, "_boxes", boxes),
          patch.object(inference, "verifier", verify),
          patch.object(inference, "_classify", classify)):
        row = evaluate(client, case, content)

    proposals = box_counts[0] if box_counts else 0
    redetected = sum(count > 0 for count in box_counts[1:])
    verified = sum(verification)
    if row["reason"] == "crab_validation_unavailable":
        stage = "inference_error"
    elif not proposals:
        stage = "no_detector_proposal"
    elif not redetected:
        stage = "crop_redetection"
    elif not verified:
        stage = "independent_verifier"
    elif row["actual"]:
        stage = "named"
    elif classifications and all(reason == "poor_image_quality" for reason in classifications):
        stage = "photo_quality"
    else:
        stage = "species_uncertain"
    return {**row, "proposals": proposals, "redetected_crops": redetected,
            "verified_crops": verified, "classifications": classifications, "stage": stage}


def summarize(rows):
    groups = {
        "non_crab": [row for row in rows if row["expected"] == "non-crab"],
        "unsupported_crab": [row for row in rows if row["expected"] == "unknown"],
        "supported_crab": [row for row in rows if row["expected"] not in {"non-crab", "unknown"}],
    }
    return {
        name: {
            "photos": len(group),
            "proposal": sum(row["proposals"] > 0 for row in group),
            "redetection": sum(row["redetected_crops"] > 0 for row in group),
            "verified": sum(row["verified_crops"] > 0 for row in group),
            "named": sum(row["actual"] is not None for row in group),
            "correct_name": sum(row["actual"] == row["expected"] for row in group),
            "stopped_at": dict(Counter(row["stage"] for row in group)),
        }
        for name, group in groups.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifests", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    rows = []
    args.output.mkdir(parents=True, exist_ok=True)
    with (TemporaryDirectory(prefix="shellfie-stage-qa-") as temporary,
          httpx.Client(timeout=30, follow_redirects=True) as source):
        directory = Path(temporary)
        settings = Settings(data_dir=directory, database_url=f"sqlite:///{(directory / 'qa.db').as_posix()}",
                            rate_limit=10_000)
        with TestClient(create_app(settings)) as client, (args.output / "cases.jsonl").open("w", encoding="utf-8") as log:
            inference = client.app.state.inference
            if getattr(inference, "verifier", None) is None or inference.detector is None:
                raise RuntimeError("Configure the experimental classifier, detector, and independent verifier first")
            version = inference.info()["version"]
            client.headers["X-CSRF-Token"] = client.get("/api/session").raise_for_status().json()["csrf_token"]
            for manifest in args.manifests:
                cases = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
                for case in cases:
                    row = trace_photo(client, inference, case, photograph(case, manifest.parent, source))
                    row["suite"] = manifest.stem
                    rows.append(row)
                    log.write(json.dumps(row) + "\n")
                    log.flush()
                print(f"{manifest.stem}: {len(cases)} photos traced", flush=True)

    fields = ["suite", "label", "expected", "source", "proposals", "redetected_crops", "verified_crops",
              "stage", "actual", "subjects", "reason", "score", "passed"]
    with (args.output / "cases.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    summary = {"model": version, **summarize(rows)}
    report = json.dumps(summary, indent=2)
    (args.output / "summary.json").write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
