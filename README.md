# Constraint-Aware LLM Decision Evaluation

Reproducible evaluation framework and Alpha 8 study artifacts for measuring decision accuracy, logical hallucination, robustness, and repeatability in constrained decision-support tasks.

This repository contains the frozen `6.0.0-alpha8` implementation, controlled and external-validation datasets, public-safe model outputs, validation reports, aggregate analyses, and article-ready tables and figures.

## Scientific freeze and post-freeze metadata

The scientific study used in the manuscript is frozen at tag `v6.0.0-alpha8`, commit `382526e95bd58854c9559ac65bc2c1c8e1cade19`, with frozen source-tree SHA-256 `bb4d1d677ab01e7909a09197249d834dafc81db2f1671f41e0efa92528b81641`.

Commits after that frozen tag modify citation, license, or documentation metadata, regenerate the public integrity manifest, and add post hoc exploratory analyses and figure scripts under `paper_analysis/`, `results/aggregate_analysis/binding_constraints/`, `results/aggregate_analysis/external_supplement/`, and `figures/`. They do not change the experimental code, datasets, prompts, model outputs, validation records, frozen analyses, or frozen scientific identifiers.

For exact reproduction of the manuscript study, use tag `v6.0.0-alpha8`.

## Study design

- Controlled benchmark: 240 base cases, balanced across SAT/UNSAT status, domain, complexity, answer label, and valid-choice count.
- Main evaluation: 7 models × 2,640 jobs = 18,480 successful records.
- Repeatability evaluation: 7 models × 180 jobs = 1,260 successful records.
- External validation: 80 independently reviewed software-engineering cases × 7 models = 560 successful records.
- External dependence structure: 40 SAT/UNSAT pairs and 10 cross-domain logical templates.
- Model-facing output contract: `{"choice":"A|B|C|D|NONE"}`.
- Constraint violations and logical-hallucination status are derived by the deterministic verifier, not by model self-report.

## Repository layout

```text
constraint_eval/                 Frozen evaluation implementation
data/                            Controlled and external datasets and audits
execution/                       Frozen execution specifications
results/
  smoke/                         Seven frozen model-environment captures
  main/                          Public-safe Main JSONL outputs and validations
  repeatability/                 Public-safe Repeatability outputs and validations
  external_validation/           Seven External outputs and validations
  aggregate_analysis/            Combined analyses and post-freeze sensitivity checks
paper_analysis/                  Reproducible post-freeze analysis scripts
tables/                          Article-ready CSV tables
figures/                         Article-ready PDF, SVG, and PNG figures
tests/                           Frozen Alpha 8 test suite
```

## Installation

Python 3.10 or newer is required.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

For the post-freeze surface-baseline and asset-building analyses:

```bash
pip install -r paper_analysis/requirements-analysis.txt
```

## Verification

Run the frozen unit-test suite:

```bash
python -m unittest discover -s tests -v
```

Validate the controlled dataset:

```bash
python scripts/audit_dataset.py \
  --dataset data/article_cases.jsonl \
  --out data/article_cases_audit.reproduced.json
```

Validate and normalize the approved external dataset:

```bash
python scripts/validate_external_dataset.py \
  --dataset data/external_validation_cases.jsonl \
  --expected-count 80 \
  --out data/external_validation_dataset_audit.reproduced.json \
  --normalized-out data/external_validation_cases_runready.reproduced.jsonl
```

The frozen test report is available in `TEST_REPORT_ALPHA8.txt`. The executable source-tree identity is:

```text
bb4d1d677ab01e7909a09197249d834dafc81db2f1671f41e0efa92528b81641
```

## Rebuilding aggregate analyses

```bash
python scripts/analyze_results.py \
  --input results/main/*.jsonl \
  --out results/aggregate_analysis/main \
  --protocol ANALYSIS_PROTOCOL.md

python scripts/analyze_results.py \
  --input results/repeatability/*.jsonl \
  --out results/aggregate_analysis/repeatability \
  --protocol ANALYSIS_PROTOCOL.md

python scripts/analyze_results.py \
  --input results/external_validation/*.jsonl \
  --out results/aggregate_analysis/external_case_level \
  --protocol EXTERNAL_VALIDATION_PROTOCOL.md
```

The combined aggregate folders contain the complete analysis CSV set and input-hash manifests. Per-model intermediate analysis directories are intentionally excluded from the public release.

### Empty aggregate CSV placeholders

The aggregate-analysis pipeline emits a standard set of CSV outputs for each analysis population. When a particular analysis is not applicable to that population and therefore produces no rows, the corresponding CSV is intentionally retained as a zero-byte placeholder.

In the frozen Alpha 8 package these placeholders include:

- `results/aggregate_analysis/main/repeatability_summary.csv`
- `results/aggregate_analysis/repeatability/metamorphic_summary.csv`
- `results/aggregate_analysis/repeatability/metamorphic_family_cluster_bootstrap.csv`
- `results/aggregate_analysis/external_case_level/dataset_baseline_summary.csv`
- `results/aggregate_analysis/external_case_level/metamorphic_summary.csv`
- `results/aggregate_analysis/external_case_level/metamorphic_family_cluster_bootstrap.csv`
- `results/aggregate_analysis/external_case_level/repeatability_summary.csv`

These files do not represent failed or missing analyses. Applicable results are contained in the corresponding non-empty aggregate outputs; repeatability results are reported under `results/aggregate_analysis/repeatability/`, Main metamorphic results under `results/aggregate_analysis/main/`, and dependence-aware external analyses under `results/aggregate_analysis/external_clustered/`.

## Rebuilding post-freeze analyses and article assets

```bash
python paper_analysis/scripts/analyze_external_clustered.py \
  --dataset data/external_validation_cases_runready.jsonl \
  --input results/external_validation/*.jsonl \
  --out results/aggregate_analysis/external_clustered

python paper_analysis/scripts/analyze_surface_baselines.py \
  --dataset data/article_cases.jsonl \
  --out results/aggregate_analysis/surface_baselines

python paper_analysis/scripts/build_paper_assets.py \
  --main results/aggregate_analysis/main \
  --repeatability results/aggregate_analysis/repeatability \
  --external-case results/aggregate_analysis/external_case_level \
  --external-clustered results/aggregate_analysis/external_clustered \
  --surface results/aggregate_analysis/surface_baselines \
  --main-input results/main/*.jsonl \
  --repeatability-input results/repeatability/*.jsonl \
  --external-input results/external_validation/*.jsonl \
  --out reproduced_paper_assets
```

No model inference is performed by these commands.

### Post hoc analyses added after the freeze

These analyses are exploratory and are not part of the frozen confirmatory protocol. A stated constraint is called binding when at least one of the four displayed options violates it.

```bash
python paper_analysis/scripts/analyze_binding_constraints.py \
  --dataset data/article_cases.jsonl \
  --input results/main/*_main.jsonl \
  --out results/aggregate_analysis/binding_constraints

python paper_analysis/scripts/analyze_external_supplement.py \
  --dataset data/external_validation_cases_runready.jsonl \
  --input results/external_validation/*_external.jsonl \
  --clustered results/aggregate_analysis/external_clustered \
  --out results/aggregate_analysis/external_supplement

python paper_analysis/scripts/build_overview_figures.py \
  --tables tables \
  --out figures
```

The first reports the binding and non-binding constraint structure of the controlled benchmark, outcomes by number of binding constraints and by distractor-constraint load, and constraint-type violation rates restricted to binding constraints. The second reports the constraint structure of the external cases and the resolution of the pair- and template-clustered tests. The third rebuilds the two overview figures from the article-ready tables. These scripts write CSV files with LF line endings.

## Public-release sanitization

The hosted-model JSONL files are public-safe copies. Organization, project, request, and response identifiers were removed from API metadata. Prompts, model responses, evaluation fields, token counts, latency values, job identities, and scientific outcomes were not changed.

Absolute local filesystem paths were replaced with repository-relative paths in validation and freeze records. The public `STUDY_FREEZE.json` records the SHA-256 of the original private freeze and documents this path-only transformation.

The independent-review workbook was re-exported to remove Office absolute-path metadata. Its four worksheets, cell values, and formulas were verified before and after export. Details are recorded in `PUBLIC_SANITIZATION_REPORT.json`.

## Protocol and reporting guidance

- Confirmatory analysis rules are defined in `ANALYSIS_PROTOCOL.md`.
- External-study rules are defined in `EXTERNAL_VALIDATION_PROTOCOL.md`.
- Use the 40-pair clustered analysis as the primary external uncertainty correction.
- Use the 10-template clustered analysis as a conservative sensitivity analysis.
- Treat model comparisons as comparisons of recorded deployment configurations, not intrinsic model-family rankings.
- Report format failures separately from logical-hallucination-eligible outputs.

## Integrity

- `PUBLIC_ARTIFACT_MANIFEST.json` records the SHA-256 and byte size of every released file except itself. On `main` it was regenerated after the post-freeze metadata commits; its hashes are computed on the files as committed, with the LF line endings enforced by `.gitattributes`, so they verify against a fresh clone.
- The manifest stored at tag `v6.0.0-alpha8` describes the release as originally packaged. Its 48 CSV entries were hashed with CRLF line endings, so in a clone of the tag they match only after converting those files from LF to CRLF; the CSV contents are otherwise identical.
- `PUBLIC_SANITIZATION_REPORT.json` records the privacy transformations and verification results.
- `STUDY_FREEZE.json.sha256` identifies the public path-sanitized freeze record.
- `data/EXTERNAL_VALIDATION_FINAL_MANIFEST.txt` identifies the final approved external-validation artifacts.

## Citation and licensing

Citation metadata is provided in `CITATION.cff`.

The software is released under the MIT License. The released research datasets and review artifacts are licensed under CC BY 4.0 as described in `DATA_LICENSE.md`.
