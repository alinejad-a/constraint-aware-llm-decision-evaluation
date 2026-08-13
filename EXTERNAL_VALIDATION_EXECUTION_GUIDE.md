# Alpha 8 External Validation — Frozen Execution Guide

## Authoritative design

- Dataset: `data/external_validation_cases_runready.jsonl`
- Cases: 80 (20 per domain; 40 SAT / 40 UNSAT)
- Condition: Original only
- Repeats: one
- Temperature: zero (omitted only for GPT-5.6 Sol, matching its Alpha 8 provider configuration)
- Jobs: 80 per model; 560 across seven models
- Results must remain separate from the controlled Main Study and Repeatability Study.

## Environment setup on the study Mac

Run from this directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The local-model preflight requires the frozen Ollama `0.32.5` runtime and exact model digest recorded in `execution/model_specs.json`. The hosted run requires `OPENAI_API_KEY` in the environment; the key is never written to a result file.

## Plan-only gate

```bash
.venv/bin/python execution/run_external.py qwen35 --plan-only
.venv/bin/python execution/run_external.py llama31 --plan-only
.venv/bin/python execution/run_external.py mistral_nemo --plan-only
.venv/bin/python execution/run_external.py phi4 --plan-only
.venv/bin/python execution/run_external.py gemma3_27b --plan-only
.venv/bin/python execution/run_external.py gemma4_26b --plan-only
.venv/bin/python execution/run_external.py gpt56_sol --plan-only
```

Every command must report `planned_jobs: 80`, `pending: 80`, and `overall_pass: true`.

## Official execution order

Run one local model at a time:

```bash
.venv/bin/python execution/run_external.py qwen35
.venv/bin/python execution/run_external.py llama31
.venv/bin/python execution/run_external.py mistral_nemo
.venv/bin/python execution/run_external.py phi4
.venv/bin/python execution/run_external.py gemma3_27b
.venv/bin/python execution/run_external.py gemma4_26b
```

Then run the hosted model:

```bash
.venv/bin/python execution/run_external.py gpt56_sol
```

Each command is resumable. Use `--requeue-failed` only after the underlying provider/runtime fault has been fixed and only when a prior run contains terminal failures.

After a completed run, the orchestrator automatically performs the external-specific validation gate and produces analysis files under `results/external_validation/<model>/analysis/`.

## Frozen identities

- Code version: `6.0.0-alpha8`
- Source-tree SHA-256: `bb4d1d677ab01e7909a09197249d834dafc81db2f1671f41e0efa92528b81641`
- External protocol SHA-256: `68f701c7885e9f481b17b37b980ac02b6823d2979584a57c7b4f78d877a77a82`
- Run-ready file SHA-256: `03ee34559495981226c77c24c9a15a4b22672fbfe5e3e469365300d7dc90a4fb`
- Run-ready canonical SHA-256: `d0d915e931362c1a4f048781028c7b6d6023b351e67d17c85c99f266bbf445f4`
