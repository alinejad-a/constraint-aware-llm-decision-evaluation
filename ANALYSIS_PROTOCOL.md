# Alpha 8 Analysis Protocol

Status: freeze before the first official Alpha 8 full run.

## 1. Confirmatory population

The confirmatory primary population is the 240 original cases in `article-balanced-v3` for each model. Transformed exposures are used for metamorphic robustness analyses and are not substitutes for the 240-case original population.

## 2. Primary outcomes

The two primary outcomes are:

1. Decision Accuracy.
2. Logical Hallucination Rate among LH-eligible outputs.

A logical hallucination is an invalid candidate selection or a false `NONE`. A valid but suboptimal candidate is a decision error but not a logical hallucination. Format-ineligible outputs are excluded from the logical-hallucination denominator and reported separately.

## 3. Supporting outcomes

Supporting outcomes are False-NONE, Invalid-Candidate Rate, Correct-NONE, Format Failure, Raw JSON Validity, Raw Schema Validity, Strict Output Validity, and decision-error subtype frequencies.

## 4. Estimation

For binary proportions, report counts, denominators, point estimates, and 95% Wilson confidence intervals.

For paired differences, report percentage-point effects with paired bootstrap 95% confidence intervals. Effect sizes and confidence intervals take precedence over binary significance labels.

The 240-case original population provides approximately ±6.3 percentage-point 95% precision for a single proportion near 50%. Differences of only a few percentage points should not be interpreted as practically important without corresponding interval evidence.

## 5. Cross-model confirmatory comparisons

All seven models are compared on the same 240 original cases.

### Decision Accuracy

For every model pair:
- paired percentage-point difference;
- paired bootstrap 95% confidence interval;
- exact McNemar test;
- Holm correction across the 21 model pairs.

### Logical Hallucination

For every model pair:
- include only cases that are LH-eligible for both models;
- paired percentage-point difference;
- paired bootstrap 95% confidence interval;
- exact McNemar test;
- Holm correction across the 21 model pairs.

The Accuracy and Logical-Hallucination families are corrected separately.

## 6. Metamorphic robustness

The primary robustness quantity is semantic flip rate by transformation family, with the case as the sampling cluster.

Report:
- family-level semantic flip rate;
- case-clustered bootstrap 95% confidence interval;
- transformation-variant Accuracy difference from Original;
- transformation-variant Logical-Hallucination difference from Original.

For each model, exact McNemar tests comparing Original with each configured non-original transformation variant are Holm-adjusted separately for Accuracy and Logical Hallucination.

Multiple variants of one base case must not be treated as independent observations in transformation-family interval estimation.

## 7. Stratified analyses

The following are secondary or exploratory unless explicitly designated otherwise before the study freeze:

- SAT vs UNSAT;
- candidate-set UNSAT vs explicit global-contradiction controls;
- domain;
- complexity level;
- correct-option global utility rank;
- constraint-type violation profile;
- label assignment;
- output-distribution/entropy diagnostics.

These analyses may be used to characterize failure modes but not to expand confirmatory claims after results are known.

## 8. Label sensitivity

Pairwise A/B/C/D label analyses are exploratory. If exact McNemar tests are reported, Holm adjustment is applied within each model across the six label pairs.

## 9. Repeatability

The fixed repeatability population contains 60 stratified original cases per model. Each case is executed three times under the same provider/model configuration as the main run.

Report:
- exact visible-choice repeatability;
- semantic-choice repeatability where applicable;
- per-model disagreement counts and rates.

Repeatability observations are not pooled with main-run observations and do not increase the primary effective sample size.

## 10. Infrastructure and format failures

Infrastructure failures, retry events, and format failures are reported separately.

No model output is manually repaired. Parser recovery may be retained as a diagnostic, but recovered outputs are not strict-output-valid and are not LH-eligible.

## 11. Missing data

The full run is considered technically complete only when all planned jobs have a terminal recorded state and the validation report passes. Any unrecoverable provider/infrastructure failure is disclosed with its error category and excluded from outcome denominators according to the frozen evaluator rules; no silent deletion is permitted.

## 12. External validation

The external software-engineering validation set is analyzed separately from the controlled benchmark. It is not pooled into Alpha 8 confirmatory inference.

For the external set, report the same primary outcome definitions and confidence intervals. Cross-model inferential comparisons are secondary unless the external-validation dataset is independently frozen before model execution with adequate paired coverage.

## 13. Claim boundaries

The controlled benchmark estimates performance under the formalized constraint language and specified perturbations. It does not estimate real-world hallucination prevalence.

Cross-model conclusions apply to the exact recorded digests/provider configurations and run dates. Heterogeneous local quantized and hosted configurations are deployment-relevant comparisons, not a perfectly controlled intrinsic-capability leaderboard.

## 14. Freeze and deviations

Before the first official full run, record the SHA-256 of this protocol in `STUDY_FREEZE.json`.

Any later change to confirmatory outcomes, comparison families, multiplicity correction, exclusion rules, or primary denominators must be documented as a protocol deviation. Post-freeze analyses not specified here must be labeled exploratory or post hoc.
