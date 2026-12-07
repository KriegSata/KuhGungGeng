# Calibration, rejection diagnostics and independent coverage

2026-12-07. User authorized these three evaluation tasks. Calibration and historical regression diagnostics have run; independent evaluation for six species remains blocked by missing data. No active weights, `.env`, frozen assignments, training admission or runtime thresholds changed. The sealed test set remains unopened.

## Calibration candidate

[Full candidate report](calibration.json). The RTX5060 evaluated all153 reviewed native crops from138 frozen calibration photos. Full eight-class vectors were retained in `runs/calibration-v1/result/raw-calibration/`. The cached124-crop development validation predictions were reused, not inferred again. Model and manifest hashes, class order and calibration/validation group separation were checked.

Original logits are unavailable. Temperature uses `softmax(log(max(p,1e-12))/T)` on full vectors, with equal total fitting weight per frozen leakage group. A predeclared0.5–5 temperature grid minimizes group-weighted NLL. Confidence/margin candidates maximize group-weighted coverage subject to apparent error<=5%, at least10 accepted crops and three accepted groups; these are fitting constraints, not a statistical error guarantee. No sealed test or negative/unknown examples enter this fit.

Selected candidate: **T=1.14543, confidence0.75, margin0.25**. Support covers Asian shore and three-spot crabs only. No per-class thresholds were fitted for unsupported species.

| Measurement | Before: T1, confidence0.70 / margin0.15 | Fitted candidate |
|---|---:|---:|
| Calibration top-1 correct | 144/153 | 144/153 |
| Calibration accepted / wrong named | 140 /4 | 135 /2 |
| Cached validation top-1 correct | 117/124 | 117/124 |
| Cached validation accepted / wrong named | 119 /6 | 117 /5 |

The before rule is the saved classifier baseline rule; it is distinct from the live EMA's provisional0.75/0.15 policy. Temperature preserves top-1 order. Calibration NLL improved slightly,0.20183→0.19956, but ECE15 worsened,0.06231→0.07831. The threshold change abstains more and provides only a small development improvement. This mixed result is **not activated**: it does not establish calibration for the other six species, unfamiliar-species rejection, or probabilities aggregated by live EMA. Reported calibration error/threshold outcomes are apparent fit results; cached validation also participated in model selection.

Command completed once:

```powershell
.venv-training/Scripts/python.exe -m ml.calibrate_reviewed runs/calibration-v1/result
```

The CLI preserves existing outputs, requires the matching validation/model/dataset hashes, and refuses test capture. Do not rerun it over this version or tune against sealed test results.

## Non-crab and unknown-species regression

[Measured report](rejection-regression.json). Cached194 historical QA images with exact recorded checksums and attribution/licenses preserved:109 source-labeled non-crabs,39 source-labeled unfamiliar crabs,46 supported-species photos. Acquisition used the recorded public image URLs; subsequent inference ran locally under the external Python socket/DNS guard. No cache downloads are needed to repeat the evaluation offline.

The current candidate pair, default live policy and CUDA0 were used. Each photo received four fresh pipeline updates in its own camera session. These are repeated stills, not independently captured frames or tracking clips. Calibration candidate parameters were **not** applied.

| Historical source category | Photos | Photos receiving a wrong known-species name |
|---|---:|---:|
| Non-crab | 109 | **9** |
| Unknown crab outside the eight classes | 39 | **13** |

Non-crab failures include lobster, mantis shrimp, octopus and starfish examples. Unknown crabs should retain crab detection where possible; the failure is assigning a supported species name. Repetition/EMA does not prevent a consistently wrong confident name. Unknown rejection is therefore not solved. Raw proposals appeared on102/109 non-crab photos, which further shows why internal detection proposals cannot be treated as verified public boxes.

These old QA photos influenced previous model development and use source labels rather than new human approval. They are **regression diagnostics**, not independent release acceptance or newly admitted detector negatives. No rejected crab-review photos were repurposed as negatives. Exact/canonical checks found no overlap with reserved frozen calibration/test pixels. All original frozen, active-model and lock checksums passed.

Local artifacts: `runs/rejection-regression-v1/cases.jsonl`, `acquisition.json`, `predictions.jsonl`, `results.json` and `images/`. Commands already completed:

```powershell
.venv-training/Scripts/python.exe -m ml.evaluate_rejection prepare runs/rejection-regression-v1
.venv-training/Scripts/python.exe -m ml.evaluate_rejection evaluate runs/rejection-regression-v1
```

The prepare command may acquire missing images online; the evaluate command installs the offline network guard before model imports and refuses to overwrite results. No people/hand-only examples are present, so their rejection remains unassessed. The historical supported-species results in the report are also regression only, not independent accuracy for the six missing species.

Human category/species verification is requested in the [194-photo packet,33 pages](../../../data/review/rejection-regression-label-review-v1.pdf). Expected labels are source assertions; Named labels are model output. Reply with corrections using REG IDs or explicitly confirm the expected labels. No training admission follows from review approval. PDF page count and first-page layout were checked.

## Independent six-species evaluation

[Metadata-only coverage audit](independent-coverage.json) records photos, objects and groups per frozen partition. The missing independent validation species remain:

- Mangrove land crab — `cardisoma-carnifex`
- Crucifix crab — `charybdis-feriata`
- Horn-eyed ghost crab — `ocypode-ceratophthalma`
- Blue swimming crab — `portunus-pelagicus`
- Spanner crab — `ranina-ranina`
- Giant mud crab — `scylla-serrata`

All six have training examples, but no eligible independent holdout groups. Earlier source/session records and fresh media were explicitly unavailable. A new random split, file renaming, augmentation, historical QA scores or reuse of training photos cannot supply independent evidence. Full eight-species accuracy remains null; no substitute score is reported.

[Intake CSV](missing-species-intake.csv) lists the six species with empty evidence fields. Completing evaluation requires new independently sourced images/videos or verifiable group records, human species verification, rights and capture/observer grouping, followed by checks against the existing training/history identities. People/hand rejection examples are also required. Do not invent capture dates/group IDs, move exposed images to holdouts or train on reserved evaluation images.

## Checks and next action

Ten focused calibration/rejection-summary tests passed. They cover normalized vectors, temperature behavior, equal group weighting, unsupported-species reporting, sealed split refusal and the distinction between permissible unknown-crab boxes and false known-species names. Protected checks and the human-review state are in [verification.json](verification.json). Broader relevant evaluation/training preparation checks are recorded in the handoff after integration.

Next: verify historical labels, obtain the missing independent and people/hand data, and design reviewed hard-negative/unknown rejection improvements from the recorded failures. Keep this candidate calibration and model pair experimental. No retraining or promotion was performed by this evaluation task.

## Confirmation test requested by user

Actual CUDA inference repeated on all194 cached photos in `runs/rejection-confirmation-v2/`:776 pipeline updates under the offline guard, without downloads. [Confirmation](confirmation-v2.json) reproduces previous failures exactly:9/109 non-crab false names,13/39 unknown-crab false known names. Among46 historical known-species photos,27 received a name and21 received only the expected name. These whole-frame live-pipeline diagnostics differ from classifier-only reviewed-crop accuracy. All35 relevant software tests passed; protected checksums were unchanged. Human label review remains pending; asking for a test did not approve the labels. No runtime calibration, retraining or promotion occurred.
