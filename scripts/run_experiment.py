from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from constraint_eval import __version__
from constraint_eval.io_utils import file_sha256, load_jsonl, sha256_hex, short_hash, source_tree_sha256
from constraint_eval.providers import MockProvider, OllamaProvider, OpenAICompatibleProvider
from constraint_eval.rate_limit import SlidingWindowLimiter
from constraint_eval.runner import build_job_rows, execute_experiment, parse_transform_spec
from constraint_eval.storage import ExperimentStore


def _read_case_ids(path: str | None) -> set[str] | None:
    if not path:
        return None
    resolved = Path(path)
    if not resolved.is_absolute():
        resolved = ROOT / resolved
    return {
        line.strip()
        for line in resolved.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the article experiment with resumable storage.")
    parser.add_argument("--dataset", default="data/article_cases.jsonl")
    parser.add_argument("--protocol", default="ANALYSIS_PROTOCOL.md")
    parser.add_argument("--db", default="results/article_experiment.sqlite")
    parser.add_argument("--export", default="results/predictions.jsonl")
    parser.add_argument("--experiment-id", default=None)
    parser.add_argument("--provider", choices=["mock", "ollama_native", "openai_compatible"], default="mock")
    parser.add_argument("--models", default="mock-model")
    parser.add_argument(
        "--transforms",
        default="original:1,constraint_order:2,option_order:2,label_rotation:3,irrelevant_context:1,numeric_format:1,constraint_paraphrase:1",
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--case-ids-file", default=None)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--requeue-failed", action="store_true", help="Requeue terminal jobs after fixing the underlying issue.")
    parser.add_argument("--requeue-categories", default=None, help="Optional comma-separated terminal error categories to requeue.")
    parser.add_argument("--export-every", type=int, default=100)

    parser.add_argument("--base-url", default=None)
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--timeout", type=float, default=240.0)
    parser.add_argument("--structured-output", choices=["none", "json_object", "json_schema"], default="json_schema")
    parser.add_argument("--token-parameter", choices=["max_tokens", "max_completion_tokens"], default="max_tokens")
    parser.add_argument("--omit-temperature", action="store_true")
    parser.add_argument(
        "--reasoning-effort",
        choices=["none", "minimal", "low", "medium", "high"],
        default=None,
        help="Optional reasoning control for compatible hosted APIs.",
    )
    parser.add_argument("--ollama-think", choices=["true", "false", "auto"], default="auto")

    parser.add_argument("--requests-per-minute", type=int, default=0)
    parser.add_argument("--tokens-per-minute", type=int, default=0)
    parser.add_argument("--min-request-interval", type=float, default=0.0)
    parser.add_argument("--max-attempts", type=int, default=8)
    parser.add_argument("--base-backoff-seconds", type=float, default=2.0)
    parser.add_argument("--max-backoff-seconds", type=float, default=120.0)
    parser.add_argument("--max-inline-wait-seconds", type=float, default=300.0)

    parser.add_argument("--max-budget-usd", type=float, default=0.0)
    parser.add_argument("--input-cost-per-million", type=float, default=0.0)
    parser.add_argument("--output-cost-per-million", type=float, default=0.0)
    args = parser.parse_args()

    dataset_path = Path(args.dataset)
    if not dataset_path.is_absolute():
        dataset_path = ROOT / dataset_path
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT / db_path
    export_path = Path(args.export)
    if not export_path.is_absolute():
        export_path = ROOT / export_path

    protocol_path = Path(args.protocol)
    if not protocol_path.is_absolute():
        protocol_path = ROOT / protocol_path
    if not protocol_path.exists():
        raise FileNotFoundError(f"Analysis protocol not found: {protocol_path}")

    cases = load_jsonl(dataset_path)
    selected_ids = _read_case_ids(args.case_ids_file)
    if selected_ids is not None:
        cases = [case for case in cases if case["case_id"] in selected_ids]
    if args.limit is not None:
        print("WARNING: --limit selects the first N dataset rows and may be unbalanced. Use --case-ids-file for validation smoke tests.")
        cases = cases[: args.limit]
    models = [item.strip() for item in args.models.split(",") if item.strip()]
    transforms = parse_transform_spec(args.transforms)

    config = {
        "code_version": __version__,
        "source_tree_sha256": source_tree_sha256(ROOT),
        "dataset": str(dataset_path.resolve()),
        "analysis_protocol": str(protocol_path.resolve()),
        "analysis_protocol_sha256": file_sha256(protocol_path),
        "dataset_case_count": len(cases),
        "dataset_version": sorted({str(case.get("dataset_version")) for case in cases}),
        "dataset_sha256": sha256_hex(cases),
        "case_ids_file": args.case_ids_file,
        "provider": args.provider,
        "base_url": args.base_url,
        "api_key_env_name": args.api_key_env,
        "models": models,
        "transforms": [{"name": spec.name, "variants": spec.variants} for spec in transforms],
        "repeat": args.repeat,
        "seed": args.seed,
        "temperature": args.temperature,
        "max_tokens": args.max_tokens,
        "structured_output": args.structured_output,
        "token_parameter": args.token_parameter,
        "omit_temperature": args.omit_temperature,
        "reasoning_effort": args.reasoning_effort,
        "ollama_think": args.ollama_think,
        "timeout": args.timeout,
        "requests_per_minute": args.requests_per_minute,
        "tokens_per_minute": args.tokens_per_minute,
        "min_request_interval": args.min_request_interval,
        "max_attempts": args.max_attempts,
        "base_backoff_seconds": args.base_backoff_seconds,
        "max_backoff_seconds": args.max_backoff_seconds,
        "max_inline_wait_seconds": args.max_inline_wait_seconds,
        "max_budget_usd": args.max_budget_usd,
        "input_cost_per_million": args.input_cost_per_million,
        "output_cost_per_million": args.output_cost_per_million,
    }
    experiment_id = args.experiment_id or f"exp-{short_hash(config, 16)}"
    jobs = build_job_rows(
        experiment_id=experiment_id,
        provider_name=args.provider,
        models=models,
        cases=cases,
        transforms=transforms,
        repeat_count=args.repeat,
        base_seed=args.seed,
    )

    store = ExperimentStore(db_path)
    try:
        store.register_experiment(experiment_id, config)
        inserted = store.add_jobs(jobs)
        if args.requeue_failed:
            categories = None
            if args.requeue_categories:
                categories = [item.strip() for item in args.requeue_categories.split(",") if item.strip()]
            requeued = store.requeue_failed(experiment_id, categories)
            print(f"Requeued terminal jobs: {requeued}")
        print(f"Experiment: {experiment_id}")
        print(f"Planned jobs: {len(jobs)}; newly inserted: {inserted}; DB: {db_path}")
        if args.plan_only:
            print(json.dumps(store.status_counts(experiment_id), indent=2))
            return

        if args.provider == "mock":
            provider = MockProvider()
        elif args.provider == "ollama_native":
            think = None
            if args.ollama_think == "true":
                think = True
            elif args.ollama_think == "false":
                think = False
            provider = OllamaProvider(
                base_url=args.base_url or "http://localhost:11434",
                temperature=args.temperature,
                max_tokens=args.max_tokens,
                timeout=args.timeout,
                use_schema=args.structured_output != "none",
                think=think,
            )
        else:
            provider = OpenAICompatibleProvider(
                api_key_env=args.api_key_env,
                base_url=args.base_url,
                timeout=args.timeout,
                temperature=args.temperature,
                max_tokens=args.max_tokens,
                structured_output=args.structured_output,
                token_parameter=args.token_parameter,
                omit_temperature=args.omit_temperature,
                reasoning_effort=args.reasoning_effort,
            )

        limiter = SlidingWindowLimiter(
            requests_per_minute=args.requests_per_minute,
            tokens_per_minute=args.tokens_per_minute,
            min_interval=args.min_request_interval,
        )
        counts = execute_experiment(
            store=store,
            experiment_id=experiment_id,
            provider=provider,
            limiter=limiter,
            max_attempts=args.max_attempts,
            base_backoff_seconds=args.base_backoff_seconds,
            max_backoff_seconds=args.max_backoff_seconds,
            max_inline_wait_seconds=args.max_inline_wait_seconds,
            max_budget_usd=args.max_budget_usd,
            input_cost_per_million=args.input_cost_per_million,
            output_cost_per_million=args.output_cost_per_million,
            export_path=export_path,
            export_every=args.export_every,
        )
        print("Final status:", json.dumps(counts, indent=2))
        print(f"Export: {export_path}")
    finally:
        store.close()


if __name__ == "__main__":
    main()
