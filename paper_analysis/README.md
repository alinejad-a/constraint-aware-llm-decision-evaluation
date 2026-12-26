# Paper-analysis scripts

These scripts reproduce the post-freeze analyses and article assets that were
added after the Alpha 8 model runs were completed. They do not rerun model
inference and do not modify the frozen `6.0.0-alpha8` implementation.

## Files

- `scripts/analyze_external_clustered.py`: computes pair- and template-clustered
  external-validation estimates and pairwise comparisons.
- `scripts/analyze_surface_baselines.py`: evaluates prompt-visible shallow
  baselines for binary satisfiability and five-way decision prediction.
- `scripts/build_paper_assets.py`: builds the article-ready tables, figure,
  sanitized aggregate-analysis manifests, and handoff summary.
- `scripts/analyze_binding_constraints.py`: post hoc, exploratory. Classifies
  every stated constraint of the controlled benchmark as binding (violated by at
  least one displayed option) or non-binding, and reports outcomes by number of
  binding constraints, by distractor-constraint load, and constraint-type
  violation rates restricted to binding constraints.
- `scripts/analyze_external_supplement.py`: post hoc, exploratory. Reports the
  constraint structure of the external cases and the resolution of the pair-
  and template-clustered pairwise tests.
- `scripts/build_overview_figures.py`: rebuilds the two overview figures
  (original-case performance and metamorphic flip rates) from the article-ready
  tables.
- `requirements-analysis.txt`: additional Python dependencies required by the
  post-freeze analyses.

The frozen raw JSONL outputs are the inputs to these scripts. No values in the
article-ready tables or figures are entered manually.
