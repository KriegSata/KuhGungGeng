# Asian shore crab photo downloader

Script: `scripts/download_asian_shore_crabs.py`. Target species: **Hemigrapsus sanguineus**, iNaturalist taxon **48904**. The script uses the API rather than search-engine thumbnails or the conflicting older folder labels.

Latest completed expansion, 2026-12-07: **1,000 photos in one flat folder**, `C:\Users\User\Documents\new crab picture`. All 1,000 decoded successfully, matched their checksums and have unique source-byte/decoded hashes. The collection covers 662 observations and 239 observers, approximately 461 MB. Licenses: 756 CC BY, 59 CC BY-SA, 185 CC0. Two original-size photos were retained; the remaining 998 use the large variant. [Verified v2 summary](qa/asian-shore-online-v2/collection-summary.json). Destination `sources.jsonl` SHA-256: `89f521b3ac412292925901f130b265c2e6d5811b14c124662f435522c4328cc8`. No image was promoted to a reviewed training label.

The [initial 100-photo snapshot](qa/asian-shore-online-v1/collection-summary.json) is historical evidence. Its files and exact manifest prefix were preserved when appending the additional 900 photos; do not repeat the completed download.

From the repository root:

```powershell
.venv\Scripts\python.exe scripts/download_asian_shore_crabs.py --output 'C:\Users\User\Documents\new crab picture' --limit 100
```

`--limit` is the target total, including downloads already recorded in that directory (maximum 2,000). Running again verifies recorded file checksums and resumes without overwriting image files. To request a larger collection, increase the limit, for example `--limit 200`.

The 1,000-photo expansion retains the same research-grade/exact-species/photo-license filters. Since only 708 observations match the initial query, the expansion allows three distinct photos per observation and up to 50 per observer. First views from new observations are planned before additional views. All related views retain the same `observation_group`; they must not be split across training/evaluation.

Final view distribution: 389 observations with one photo, 208 with two and 65 with three. Two duplicate-content candidates and two undersized images were skipped during the expansion. These are 1,000 distinct image files, not a claim of 1,000 independent crabs or capture sessions.

```powershell
.venv\Scripts\python.exe scripts/download_asian_shore_crabs.py --output 'C:\Users\User\Documents\new crab picture' --limit 1000 --size large --workers 16 --max-per-observation 3 --max-per-observer 50
```

An optional `--observation-cache` accepts the already fetched API metadata snapshot, avoiding repeated metadata queries. The expansion snapshot is `data/curation/asian-shore-online-v2/observations.json`; its checksum is recorded in the download summary when used. It contains 708 observation records, 1,285 unique eligible photo IDs before view/observer caps and image-content checks.

Defaults: one photo per research-grade observation, maximum five per observer, minimum decoded short side 256 pixels, 1024-pixel maximum image variant, and four concurrent media transfers (up to 16 configurable). API queries start at most once per second; media transfers start at most four times per second and aggregate image reads are capped at 1 MiB/s, below 5 GB/hour. The prefetch window is bounded to twice the worker count. Use `--size original` for the original-size variant or `--workers 1` for serial transfers. Exact source-byte and decoded-image duplicates are skipped. Perceptual hashes are recorded for later near-duplicate review. These settings add variety without claiming independent subjects/sessions.

The API's `photo_license` filter only guarantees that an observation has at least one matching photo, so the script **also checks each downloaded photo's license**. It accepts CC0, CC BY and CC BY-SA and preserves API attribution. API request pacing and size variants follow [iNaturalist recommended practices](https://www.inaturalist.org/pages/api+recommended+practices) and the [official API specification](https://github.com/inaturalist/iNaturalistAPI/blob/main/lib/views/swagger_v1.yml.ejs).

The requested directory contains downloaded JPEG/PNG files alongside:

- `sources.jsonl`: observation/photo links, download URLs, per-photo license codes and attribution, observer IDs, observation dates, checksums, decoded dimensions and grouping hints.
- `download-summary.json`: counts, license distribution and skipped/error totals for the latest invocation.
- `download-errors.jsonl`: individual download failures, if any; remaining candidates continue.
- `README-download.txt`: collection/review/attribution notes.

Image bytes remain as downloaded. License versions are not invented from unversioned API codes; each source photo page remains the reference. Keep applicable attribution/license notices with any reused images.

These are **unreviewed online candidates**. Research-grade source identification does not become completed Shellfie species/box review. The script does not assign splits, certify detector negatives, replace older photos, train models or change `best.pt`. Review species, image suitability, boxes and related-source groups before admitting them to the ML pipeline.

Validation: five focused tests cover per-photo license/exact-taxon restrictions, decoded duplicates and minimum dimensions, checksum/path checks during resume, multi-view caps/ordering, and a complete mocked concurrent download/resume preserving attribution, related-view grouping and unrelated files. No new packages are needed in the existing project `.venv`.
