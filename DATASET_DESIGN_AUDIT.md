# Dataset Design and Shortcut Audit

## Purpose

The controlled benchmark was redesigned after an earlier version was found vulnerable to utility-only and direct-contradiction shortcuts. The checks in this document are mandatory for any run retained for final inference.

## Satisfiable cases

The expected option is the highest-utility valid option, while its rank among all four displayed options is counterbalanced:

- rank 1: 30;
- rank 2: 30;
- rank 3: 30;
- rank 4: 30.

For ranks 2–4, each case contains at least one higher-utility invalid option. Feasibility checking is therefore necessary before utility maximization.

## Unsatisfiable cases

- 84 candidate-set UNSAT cases contain a constructive witness showing that the constraint set itself is satisfiable outside the four displayed candidates.
- Every candidate-set UNSAT case contains near misses: at least one displayed option violates exactly one constraint and at least two options violate at most two constraints.
- 36 explicitly contradictory cases are retained as a separately labeled control group.

## Leakage controls

- Public case IDs are opaque hashes and rows are shuffled.
- SAT and UNSAT cases use the same option-generation process and matched constraint counts.
- Generation metadata is never included in model prompts.
- Constraint-type distribution is audited.
- A fixed five-fold shallow classifier audits coarse prompt-visible SAT/UNSAT leakage.
- The classifier guardrail is evaluated both on all UNSAT cases and on SAT versus globally consistent candidate-set UNSAT cases.
- Oracle and verifier are independently implemented and differentially tested.

## Mandatory baseline results

For the frozen 240-case dataset:

- uniform random expected accuracy: 20.0%;
- always NONE: 50.0%;
- utility only: 12.5%;
- explicit contradiction then utility: 27.5%;
- exact oracle: 100.0%.

Dataset generation fails if shortcut baselines exceed their pre-specified thresholds.

## Surface-feature leakage diagnostic

The fixed five-fold diagnostic uses only coarse prompt-visible summaries such as constraint-type counts, option-size/cost/utility summaries, and numeric-constraint summaries. It does not receive oracle outputs, generation metadata, validity labels, or verifier results.

For the frozen dataset:

- SAT vs all UNSAT balanced accuracy: approximately 67.9% (guardrail ≤72%);
- SAT vs candidate-set UNSAT balanced accuracy: approximately 62.5% (guardrail ≤66%).

The first comparison includes deliberately explicit contradiction controls and is expected to be more distinguishable. The second is the primary construction-leakage guardrail. These thresholds guard against gross leakage; they are not a proof of indistinguishability.
