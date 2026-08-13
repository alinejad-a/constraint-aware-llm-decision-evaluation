# Alpha 8 Execution Guide

## Pre-run checks

Activate the Alpha 8 virtual environment and run:

```bash
PYTHONPATH=. python -m unittest discover -s tests -v
python scripts/audit_dataset.py --dataset data/article_cases.jsonl --out data/article_cases_audit.json
```

Both must pass.

## Smoke stage

Use `data/smoke_12_case_ids.txt`. Each model must plan 132 jobs: 12 cases × 11 conditions.

A smoke is retained only if run validation passes and all planned jobs succeed. Keep model-specific environment captures with each smoke package.

## Study freeze

After all seven smoke runs pass, create `STUDY_FREEZE.json` with `scripts/freeze_study.py`. Do not start official full runs until the freeze record has been reviewed.

## Full stage

Each model has 240 × 11 = 2640 planned jobs. Local models should run sequentially. Resume interrupted runs by repeating the identical command against the same SQLite database.

## Repeatability stage

After all main runs, execute the fixed 60-case repeatability subset three times in Original condition for each model. Do not pool repeatability rows with main-run rows.

## External validation

The external software-engineering dataset is a separate study. It must pass `scripts/validate_external_dataset.py` and be frozen before its model runs. It is not mixed with controlled-benchmark inference.

## Public release

Sanitize hosted-provider metadata before public release and archive the final code, benchmark, public-safe outputs, analysis files, environment metadata, and freeze record in a versioned repository and DOI-backed archive.
