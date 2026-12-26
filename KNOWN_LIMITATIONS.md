# Known Limitations and Claim Boundaries

This artifact supports a controlled empirical software-engineering evaluation. The following limitations remain part of the study design and should be reflected in the manuscript.

## Benchmark scope

- The main benchmark is synthetic and controlled; it does not estimate real-world logical-hallucination prevalence.
- It covers four stylized decision-support domains, four displayed candidates, six hard-constraint types, and constraint loads of 3, 4, and 6.
- Candidate-set UNSAT and explicit global-contradiction UNSAT are distinct strata and should be reported separately when interpreting UNSAT behavior.
- The shallow surface-feature audit is a guardrail against gross construction leakage, not proof that no classifier can distinguish SAT from UNSAT.
- Only one controlled-benchmark domain is directly software-release oriented. A separate software-engineering external-validation protocol is therefore included.

## Model scope

- Results apply to the exact recorded local model digests or hosted model identifiers, provider versions, prompts, decoding controls, and run dates.
- Deterministic decoding settings do not guarantee bitwise deterministic inference across all hardware and providers.
- Hosted aliases may change if a dated immutable snapshot is unavailable.
- Local quantized models and a hosted reference are heterogeneous deployment configurations. Comparisons should not be presented as a perfectly controlled intrinsic-capability leaderboard.

## Evaluation scope

- The deterministic oracle and verifier establish correctness under the formalized constraint language, not under every possible natural-language interpretation.
- Logical hallucination is operationalized as an invalid candidate choice or false `NONE`.
- A valid but suboptimal candidate is a decision error, not a logical hallucination under this definition.
- Strict output validity, decision correctness, and logical hallucination are separate outcomes and must not be conflated.
- Metamorphic transformations are programmatically checked for oracle preservation but do not represent every possible interface perturbation.

## Statistical scope

- Confirmatory outcomes, paired comparison families, multiplicity corrections, and repeatability rules are fixed in `ANALYSIS_PROTOCOL.md`.
- Multi-variant transformation-family summaries use case-clustered bootstrap intervals so variants of one base case are not treated as independent.
- Label sensitivity, output-distribution diagnostics, and most stratified failure analyses are exploratory.
- With 240 original cases, very small percentage-point differences have limited precision and should not be over-interpreted.

## External validation

The controlled benchmark alone does not establish transfer to independently authored or application-derived software-engineering scenarios. `EXTERNAL_VALIDATION_PROTOCOL.md` specifies a separate 80-case validation workflow with independent review and adjudication. External-validation claims are appropriate only after that dataset is completed, audited, frozen, and executed.

## Post-freeze findings

The following points were identified after tag `v6.0.0-alpha8` by post hoc analyses of the frozen data. They do not change any frozen result.

- In the controlled benchmark, 685 of the 1,040 stated constraints (65.9%) are violated by none of the four displayed options in their case, and 167 of the 240 cases contain exactly one binding constraint. The nominal complexity level therefore varies distractor-constraint load rather than the number of constraints that decide feasibility. See `results/aggregate_analysis/binding_constraints/`.
- Constraint-type violation rates computed over all stated constraints mainly reflect how often each type is binding. Rates restricted to binding constraints are provided alongside the original ones.
- The local configurations were run with schema-constrained decoding that admits only the five answer values and with thinking disabled, so they produced no intermediate reasoning. The hosted configuration used a low reasoning-effort setting and consumed reasoning tokens on part of its calls. Format validity is enforced by the decoder in all configurations and is not an independent empirical outcome.
- The pre-execution oracle check verifies label rotation and constraint reordering. Paraphrase, numeric-format, irrelevant-context, and option-order transformations change only the prompt rendering, so their semantic equivalence rests on the fixed templates.
- The external cases contain two to six binding constraints each. They were frozen on 9 August 2026, the day after the Main runs finished, and before any external model execution. With ten template clusters, the exact sign-flip test cannot produce a Holm-adjusted p-value below 0.041 across 21 comparisons. See `results/aggregate_analysis/external_supplement/`.
