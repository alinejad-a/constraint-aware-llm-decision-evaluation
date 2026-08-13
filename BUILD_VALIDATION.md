# Alpha 8 Build Validation

Alpha 8 is the candidate package for a new seven-model smoke campaign before official full runs.

## Build status

- Version: `6.0.0-alpha8`
- Unit tests: 50/50 passed.
- Controlled-dataset audit: passed.
- 2,640-job mock main pipeline: completed and validated.
- Analysis pipeline: completed, including decision-error decomposition and protocol-hash recording.
- External-validation workflow: validator, schema, normalization, mock execution, and shared analysis path tested with an 80-case build fixture.

## Controlled study identity

- Dataset: `article-balanced-v3`
- Cases: 240
- Main conditions per case: 11
- Main jobs per model: 2,640
- Primary structured response: `{"choice":"A|B|C|D|NONE"}`
- Constraint-violation classification: deterministic verifier only.

The controlled dataset, model-facing prompt builder, provider JSON schema, metamorphic transforms, oracle, verifier, smoke subset, and repeatability subset are unchanged from the validated Alpha 7 choice-only design. Alpha 8 changes the internal evaluation/analysis record and study documentation, not the model-facing decision task.

## Analysis controls added in Alpha 8

- Confirmatory outcomes and multiplicity families are fixed in `ANALYSIS_PROTOCOL.md`.
- The analysis-protocol SHA-256 is stored in every experiment configuration and analysis manifest.
- Run validation checks the runtime source hash and analysis-protocol hash against the recorded run configuration.
- Obsolete primary self-report metrics were removed from parsing, evaluation, and analysis outputs.
- Decision errors are decomposed into `false_none`, `invalid_candidate`, `valid_but_suboptimal`, `format_failure`, and residual invalid-decision categories.
- `scripts/freeze_study.py` creates a post-smoke study-freeze record containing source, dataset, protocol, subset, and environment hashes.

## External validation

The package contains a separate external software-engineering validation protocol and validator. It intentionally does not contain an external study dataset. External cases must be created or derived outside the controlled generator, independently reviewed, adjudicated, audited, and frozen before model execution. This prevents the replication package from claiming external validity that has not yet been established.

Detailed machine-readable validation results are in `ALPHA8_BUILD_VALIDATION.json`.
