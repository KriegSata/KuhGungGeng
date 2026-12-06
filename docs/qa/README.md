# Shellfie model QA artifacts

The [fish-retrained verifier](../../models/crab-verifier/verifier.ts) is the
checkpoint used in local development for the fish rejection checks. Its
[calibration report](../../models/crab-verifier/calibration.json) records the
threshold and validation counts. To try it in a local development checkout,
uncomment the two verifier settings from `.env.example` in `.env` and restart
Shellfie.

- [Fish retraining comparison](fish-retrained-comparison.csv) contains the paired web results for 194 public test photos.
- [Stage-by-stage results](detection-stage-cases.csv) record where detection and identification stopped for each photo.
- [Detector experiments](../../models/experiments) contain the selected checkpoints and validation metrics from earlier trials.
- [Source manifests](manifests) contain links, checksums, and attribution for public QA and verifier-training images. The training command expects local image paths. Download any sources you have permission to reuse and point the training manifest's `photo` field to the local file.

With the local app running, use the photo QA runner.

```powershell
.venv-annotation\Scripts\python.exe scripts/qa_species.py docs/qa/manifests/qa100.jsonl
```

These are diagnostic results on selected photos. The tests that guided model
development are regression sets. Use a fresh held-out set to evaluate a new
candidate for release.
