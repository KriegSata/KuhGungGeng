"""Evaluate labeled photos through a running Shellfie web proxy."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from time import perf_counter, sleep

import httpx
from PIL import Image, ImageOps


def request(app, method, path, **kwargs):
    response = app.request(method, path, **kwargs)
    retry_after = response.headers.get("Retry-After", "")
    if response.status_code == 429 and retry_after.isdigit():
        print(f"Waiting {retry_after}s for Shellfie's request limit.", file=sys.stderr, flush=True)
        sleep(int(retry_after))
        response = app.request(method, path, **kwargs)
    return response.raise_for_status().json()


def photograph(case, directory, client):
    source = case["photo"]
    content = (client.get(source).raise_for_status().content if source.startswith("https://")
               else (directory / source).read_bytes())
    if sha256(content).hexdigest() != case["sha256"]:
        raise ValueError(f"Photo checksum changed for {case['label']}")
    with Image.open(BytesIO(content)) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail((1400, 1400))
        stream = BytesIO()
        image.save(stream, "JPEG", quality=94)
    return stream.getvalue()


def evaluate(app, case, content):
    start = perf_counter()
    upload = request(app, "POST", "/api/uploads", files={"file": ("qa.jpg", content, "image/jpeg")})
    prediction = request(app, "POST", "/api/predictions", json={"upload_id": upload["id"]})
    path = f"/api/predictions/{prediction['id']}"
    try:
        saved = app.get(path).raise_for_status().json()
        candidates = saved["candidates"]
        subjects = saved.get("subjects", [])
        labels = [subject["candidates"][0]["species_id"] for subject in subjects if subject["candidates"]]
        actual = candidates[0]["species_id"] if candidates else None
        expected = case["expected"]
        if case.get("expected_reason"):
            passed = saved["reason"] == case["expected_reason"] and not subjects and not candidates
        elif expected == "non-crab":
            passed = not subjects and not candidates
        elif expected == "unknown":
            passed = not labels and not candidates
        else:
            passed = actual == expected and labels == [expected]
        return {**case, "actual": actual, "subjects": len(subjects), "reason": saved["reason"],
                "score": candidates[0]["confidence"] if candidates else None,
                "seconds": round(perf_counter() - start, 2), "passed": passed}
    finally:
        app.delete(path).raise_for_status()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, nargs="?", default=Path("tests/crab-regression-photos.jsonl"))
    parser.add_argument("--url", default="http://127.0.0.1:5173")
    parser.add_argument("--require-pass", action="store_true")
    args = parser.parse_args()
    cases = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not cases:
        parser.error("The manifest must contain at least one photo")
    with httpx.Client(timeout=30, follow_redirects=True) as sources:
        photos = [photograph(case, args.manifest.parent, sources) for case in cases]
    with httpx.Client(base_url=args.url, timeout=90, trust_env=False) as app:
        ready = app.get("/api/ready").raise_for_status().json()
        if not ready["inference_available"]:
            raise RuntimeError("Shellfie started without inference")
        model = app.get("/api/model").raise_for_status().json()
        app.headers["X-CSRF-Token"] = request(app, "GET", "/api/session")["csrf_token"]
        results = []
        for case, photo in zip(cases, photos, strict=True):
            row = evaluate(app, case, photo)
            results.append(row)
            print(json.dumps(row), flush=True)

    non_crabs = [row for row in results if row["expected"] == "non-crab"]
    unknown = [row for row in results if row["expected"] == "unknown"]
    supported = [row for row in results if row["expected"] not in {"non-crab", "unknown"}]
    accepted = [row for row in supported if row["actual"]]
    print(json.dumps({
        "model": model["version"],
        "non_crab_false_acceptance": [sum(not row["passed"] for row in non_crabs), len(non_crabs)],
        "unsupported_species_false_acceptance": [sum(not row["passed"] for row in unknown), len(unknown)],
        "supported_species_coverage": [len(accepted), len(supported)],
        "correct_among_accepted": [sum(row["actual"] == row["expected"] for row in accepted), len(accepted)],
    }))
    return int(args.require_pass and any(not row["passed"] for row in results))


if __name__ == "__main__":
    raise SystemExit(main())
