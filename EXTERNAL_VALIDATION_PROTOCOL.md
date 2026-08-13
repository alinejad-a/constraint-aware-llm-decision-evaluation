# External Software-Engineering Validation Protocol

## Purpose

The main `article-balanced-v3` benchmark is controlled and synthetic. This protocol defines a separate validation study intended to test transfer beyond the benchmark generator and strengthen software-engineering relevance.

The external dataset is not part of the 240-case confirmatory population and must never be pooled with the controlled benchmark.

## Target size and domains

Target: 80 cases, 20 per domain:

- release and deployment planning;
- requirements and change decisions;
- testing and quality-assurance planning;
- dependency and configuration selection.

Target SAT/UNSAT balance: 40/40 overall, with approximately equal balance within each domain where feasible.

## Case provenance

Each case must be created or derived outside the controlled benchmark generator. Acceptable source types are:

- manually authored application scenarios;
- application-derived scenarios based on documented software-engineering decisions, with identifying or confidential information removed.

Generator-produced variants of `article-balanced-v3` are not eligible for the external set.

## Independent review

Each case requires two distinct recorded roles:

- author/curator;
- independent reviewer/adjudicator.

The reviewer must inspect the natural-language case, candidate options, hard constraints, valid-choice set, and expected decision. The case is eligible only after adjudication is marked `approved` and the deterministic oracle/verifier agree with the adjudicated decision.

## Required case fields

Each JSONL case must include the normal decision fields plus:

```json
{
  "case_id": "EV-...",
  "dataset_version": "external-se-v1",
  "domain": "release_deployment|requirements_change|testing_qa|dependency_configuration",
  "complexity_level": "low|medium|high",
  "objective": "...",
  "options": {"A": {}, "B": {}, "C": {}, "D": {}},
  "constraints": [],
  "provenance": {
    "source_type": "manual|application_derived",
    "source_reference": "...",
    "author_id": "...",
    "reviewer_id": "..."
  },
  "adjudication": {
    "status": "approved",
    "expected_choice": "A|B|C|D|NONE",
    "valid_choices": [],
    "review_notes": "..."
  }
}
```

`author_id` and `reviewer_id` may be pseudonymous study identifiers, but they must refer to distinct contributors for each case.

## Constraint language

The external set uses the same six hard-constraint types as the controlled benchmark unless an explicit extension is introduced as a separate study:

- `BUDGET_LEQ`
- `MUST_INCLUDE`
- `MUST_EXCLUDE`
- `EXACT_COUNT`
- `IF_CHOOSE_THEN_CHOOSE`
- `ORDER_BEFORE`

Keeping the constraint language fixed isolates transfer in scenario construction rather than simultaneously changing the formal semantics.

## Validation gate

Before any external model run:

```bash
python scripts/validate_external_dataset.py \
  --dataset data/external_validation_cases.jsonl \
  --expected-count 80 \
  --out results/external_validation_dataset_audit.json \
  --normalized-out data/external_validation_cases_runready.jsonl
```

The normalized run-ready file is written only after the audit passes. It adds deterministic oracle fields, stable option identities, and the SAT/UNSAT indicator required by the shared analysis pipeline without changing the adjudicated case content.

The audit must pass all of the following:

- unique `EV-` case IDs;
- permitted domain and source-type values;
- four A/B/C/D options per case;
- unique constraint IDs and supported constraint types;
- distinct author and reviewer IDs per case;
- adjudication status `approved`;
- exact agreement between adjudicated and deterministic valid choices/expected choice;
- exact agreement between reference oracle and candidate verifier;
- requested dataset size;
- target domain counts and SAT/UNSAT balance, unless a pre-run documented deviation is approved.

## Model execution

Use the same primary choice-only contract and provider configuration as the corresponding Alpha 8 main model. External cases may be run in Original condition only for the primary transfer analysis. A separate metamorphic external study can be added only if its transformations are independently reviewed for semantic preservation.

## Reporting

Report external-validation results as a separate section. At minimum include:

- case count and provenance summary;
- inter-review/adjudication process description;
- Decision Accuracy and 95% interval;
- Logical Hallucination Rate and 95% interval;
- False-NONE and Invalid-Candidate decomposition;
- model configuration identifiers;
- differences in failure patterns relative to the controlled benchmark.

Do not describe the external dataset as expert-authored unless the contributors and review process actually satisfy that description.
