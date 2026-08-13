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
