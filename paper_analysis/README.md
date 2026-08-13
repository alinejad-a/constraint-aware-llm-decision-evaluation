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
- `requirements-analysis.txt`: additional Python dependencies required by the
  post-freeze analyses.

The frozen raw JSONL outputs are the inputs to these scripts. No values in the
article-ready tables or figure are entered manually.
