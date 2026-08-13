from __future__ import annotations

import json
import math
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .evaluation import evaluate_model_output
from .io_utils import canonical_json, load_jsonl, short_hash, write_jsonl
from .parsing import parse_response
from .prompts import build_messages
from .providers import Provider, ProviderError
from .rate_limit import SlidingWindowLimiter
from .storage import ExperimentStore
from .transforms import apply_transform


@dataclass(frozen=True)
class TransformSpec:
    name: str
    variants: int


def parse_transform_spec(value: str) -> List[TransformSpec]:
    specs: List[TransformSpec] = []
    for token in value.split(","):
        token = token.strip()
        if not token:
            continue
        if ":" in token:
            name, count_text = token.split(":", 1)
            variants = int(count_text)
        else:
            name, variants = token, 1
        name = name.strip()
        if variants < 1:
            raise ValueError(f"Variant count must be positive for {name}")
        specs.append(TransformSpec(name=name, variants=variants))
    if not specs:
        raise ValueError("At least one transform is required")
    return specs


def _estimate_prompt_tokens(messages: List[Dict[str, str]]) -> int:
    # Conservative provider-independent estimate. Actual usage replaces it after the call.
    characters = sum(len(message.get("content", "")) for message in messages)
    return max(1, math.ceil(characters / 3.5))


def build_job_rows(
    experiment_id: str,
    provider_name: str,
    models: Sequence[str],
    cases: Sequence[Dict[str, Any]],
    transforms: Sequence[TransformSpec],
    repeat_count: int,
    base_seed: int,
) -> List[Dict[str, Any]]:
    jobs: List[Dict[str, Any]] = []
    for model in models:
        for case in cases:
            for spec in transforms:
                for variant_idx in range(spec.variants):
                    transformed = apply_transform(
                        case=case,
                        transform=spec.name,
                        variant_idx=variant_idx,
                        base_seed=base_seed,
                    )
                    messages = build_messages(
                        transformed.case,
                        transformed.option_order,
                        transformed.metadata,
                    )
                    prompt_hash = short_hash(messages, 24)
                    for repeat_idx in range(repeat_count):
                        # Repeat index is intentionally absent from transformation and prompt generation.
                        # Therefore exact repeats share the same prompt hash.
                        key_payload = {
                            "experiment_id": experiment_id,
                            "provider": provider_name,
                            "model": model,
                            "case_id": case["case_id"],
                            "transform": spec.name,
                            "variant_idx": variant_idx,
                            "repeat_idx": repeat_idx,
                            "prompt_hash": prompt_hash,
                        }
                        job_key = short_hash(key_payload, 40)
                        payload = {
                            "case": case,
                            "transformed_case": transformed.case,
                            "messages": messages,
                            "option_order": transformed.option_order,
                            "transform_metadata": transformed.metadata,
                            "dataset_version": case.get("dataset_version"),
                        }
                        jobs.append(
                            {
                                "job_key": job_key,
                                "experiment_id": experiment_id,
                                "provider": provider_name,
                                "model": model,
                                "case_id": case["case_id"],
                                "transform": spec.name,
                                "variant_idx": variant_idx,
                                "repeat_idx": repeat_idx,
                                "prompt_hash": prompt_hash,
                                "payload": payload,
                            }
                        )
    return jobs


def execute_experiment(
    store: ExperimentStore,
    experiment_id: str,
    provider: Provider,
    limiter: SlidingWindowLimiter,
    max_attempts: int,
    base_backoff_seconds: float,
    max_backoff_seconds: float,
    max_inline_wait_seconds: float,
    max_budget_usd: float,
    input_cost_per_million: float,
    output_cost_per_million: float,
    export_path: Optional[str | Path] = None,
    export_every: int = 100,
) -> Dict[str, int]:
    store.reset_stale_running(experiment_id)
    rng = random.Random(int(short_hash(experiment_id, 12), 16))
    successes_since_export = 0

    while True:
        counts = store.status_counts(experiment_id)
        unfinished = counts.get("pending", 0) + counts.get("retry_wait", 0) + counts.get("running", 0)
        if unfinished == 0:
            break

        if max_budget_usd > 0:
            spent = store.total_cost_usd(
                experiment_id, input_cost_per_million, output_cost_per_million
            )
            if spent >= max_budget_usd:
                print(
                    f"Budget guard stopped the run at ${spent:.4f}. Resume after changing --max-budget-usd."
                )
                break

        now = time.time()
        job = store.next_ready_job(experiment_id, now)
        if job is None:
            earliest = store.earliest_retry_epoch(experiment_id)
            if earliest is None:
                break
            wait_for = max(0.0, earliest - now)
            if wait_for > max_inline_wait_seconds:
                print(
                    f"Next retry is in {wait_for:.1f}s, beyond the inline wait limit. "
                    "Checkpoint is safe; rerun the same command to resume."
                )
                break
            time.sleep(min(max(wait_for, 0.2), 5.0))
            continue

        payload = job["payload"]
        messages = payload["messages"]
        estimated_tokens = _estimate_prompt_tokens(messages)
        limiter_wait = limiter.wait(estimated_tokens)
        started = time.time()

        try:
            raw_response, api_meta = provider.call(job["model"], messages)
            latency = time.time() - started
            parsed, parse_meta = parse_response(raw_response)
            evaluation = evaluate_model_output(payload["transformed_case"], parsed, parse_meta)
            usage = api_meta.get("usage") or {}
            actual_tokens = usage.get("total_tokens")
            if isinstance(actual_tokens, int):
                limiter.reconcile_tokens(estimated_tokens, actual_tokens)
            api_meta = dict(api_meta)
            api_meta["runner"] = {
                "attempt": job["attempts"],
                "limiter_wait_seconds": round(limiter_wait, 4),
                "estimated_request_tokens": estimated_tokens,
            }
            store.mark_success(
                job_key=job["job_key"],
                raw_response=raw_response,
                parse_meta=parse_meta,
                evaluation=evaluation,
                api_meta=api_meta,
                latency_s=latency,
            )
            successes_since_export += 1
            counts = store.status_counts(experiment_id)
            print(
                f"OK model={job['model']} case={job['case_id']} transform={job['transform']} "
                f"variant={job['variant_idx']} repeat={job['repeat_idx']} "
                f"choice={evaluation['choice']} expected={evaluation['expected_choice']} "
                f"done={counts.get('succeeded', 0)}"
            )
        except ProviderError as exc:
            latency = time.time() - started
            if exc.retryable and job["attempts"] < max_attempts:
                exponential = min(
                    max_backoff_seconds,
                    base_backoff_seconds * (2 ** max(0, job["attempts"] - 1)),
                )
                jitter = rng.uniform(0.0, max(0.25, exponential * 0.2))
                retry_after = exc.retry_after_seconds or 0.0
                delay = max(retry_after, exponential + jitter)
                store.mark_retry(
                    job_key=job["job_key"],
                    next_attempt_epoch=time.time() + delay,
                    category=exc.category,
                    message=exc.message,
                    http_status=exc.status_code,
                    delay_seconds=delay,
                    latency_s=latency,
                )
                print(
                    f"RETRY category={exc.category} status={exc.status_code} "
                    f"attempt={job['attempts']}/{max_attempts} wait={delay:.1f}s "
                    f"case={job['case_id']} model={job['model']} latency={latency:.2f}s"
                )
            else:
                store.mark_terminal(
                    job_key=job["job_key"],
                    category=exc.category,
                    message=exc.message,
                    http_status=exc.status_code,
                    latency_s=latency,
                )
                print(
                    f"TERMINAL category={exc.category} status={exc.status_code} "
                    f"case={job['case_id']} model={job['model']}: {exc.message[:200]}"
                )
                if exc.halt_run:
                    print("Provider requested a safe halt. Resume after fixing credentials, model access, or quota.")
                    break
        except Exception as exc:
            # Programming/data errors are terminal for the job and should remain visible.
            store.mark_terminal(
                job_key=job["job_key"],
                category="runner_or_evaluation_error",
                message=repr(exc),
                http_status=None,
                latency_s=time.time() - started,
            )
            print(
                f"TERMINAL runner error case={job['case_id']} model={job['model']}: {exc!r}"
            )

        if export_path and export_every > 0 and successes_since_export >= export_every:
            write_jsonl(export_path, store.iter_export_rows(experiment_id))
            successes_since_export = 0

    if export_path:
        write_jsonl(export_path, store.iter_export_rows(experiment_id))
    return store.status_counts(experiment_id)
