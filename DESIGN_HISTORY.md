# Experimental Design History

## Controlled-benchmark redesign

An earlier benchmark version was rejected for final inference after shortcut audits showed that a utility-only heuristic and direct-contradiction heuristic could solve an unacceptably large fraction of cases. The current `article-balanced-v3` benchmark counterbalances the correct SAT option across all four utility ranks, includes higher-utility invalid hard negatives, separates candidate-set UNSAT from explicit contradiction controls, and enforces shallow-feature leakage guardrails.

## Primary output-contract redesign

A previous primary output contract requested both the final decision and a list of violated constraints. A controlled sensitivity study on Qwen found 41/240 decision changes when the auxiliary violation-report field was removed, while an exact same-contract repeat produced 0/240 decision changes and 240/240 identical raw responses. The auxiliary requirement was therefore removed from the primary task.

The current primary output is limited to:

```json
{"choice":"A|B|C|D|NONE"}
```

Constraint violations used for logical-hallucination classification are computed exclusively by the deterministic verifier.

## Alpha 8 consolidation

Alpha 8 does not alter the controlled benchmark semantics or primary choice-only model task. It consolidates the final analysis protocol, removes obsolete self-report analysis fields, adds explicit decision-error decomposition, records the analysis-protocol hash in run metadata, provides a formal study-freeze record, and adds a separate external software-engineering validation workflow.

Earlier runs from superseded experimental versions are design-validation evidence only and are not pooled with Alpha 8 final inference.
