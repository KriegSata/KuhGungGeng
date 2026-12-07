# New photo inventory v1

2026-12-06: 60 valid images, 59 unique file hashes and decoded RGB hashes. One exact duplicate pair; no additional dHash <=4 candidate groups. Zero source-byte matches against the five available historical manifests (648 rows with source hashes, which can include overlapping records). This does not establish independence from unavailable training images or their transformed copies.

All labels, crab-presence values, provenance and rights remain unset/unreviewed. No split assignment or training was performed. Original image bytes were not changed.

Reproduction from repository root (choose a new output directory if rerunning):

```powershell
.venv\Scripts\python.exe -m ml.inventory_photos 'crab photos' docs/qa/new-photos-v1 --historical docs/qa/manifests/heldout.jsonl --historical docs/qa/manifests/fish-heldout.jsonl --historical docs/qa/manifests/qa100.jsonl --historical docs/qa/manifests/verifier-train-sources.jsonl --historical docs/qa/manifests/verifier-validation-sources.jsonl
```

`inventory.jsonl` contains one record per path. `summary.json` records the source root, manifest checksum, comparison scope and historical checksums. The duplicate copies remain listed; review packets should include only one representative and preserve the mapping.

Near-duplicate search is quadratic and uses dHash as a review heuristic. A lack of dHash matches is not proof of no shared subjects/sources. Compare original and prepared historical datasets when they become available; hold related sources/recordings together during later split assignment.
