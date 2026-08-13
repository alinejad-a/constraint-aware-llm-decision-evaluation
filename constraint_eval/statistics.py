from __future__ import annotations

import math
import random
from typing import Iterable, List, Sequence, Tuple


def wilson_interval(successes: int, n: int, z: float = 1.959963984540054) -> Tuple[float, float]:
    if n <= 0:
        return (float("nan"), float("nan"))
    p = successes / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) / n) + (z * z) / (4.0 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def exact_mcnemar_pvalue(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value using Binomial(n=b+c, p=.5)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    lower = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2.0 * lower)


def holm_adjust(pvalues: Sequence[float]) -> List[float]:
    m = len(pvalues)
    order = sorted(range(m), key=lambda idx: pvalues[idx])
    adjusted = [1.0] * m
    running = 0.0
    for rank, idx in enumerate(order):
        value = min(1.0, (m - rank) * pvalues[idx])
        running = max(running, value)
        adjusted[idx] = running
    return adjusted


def percentile(values: Sequence[float], probability: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    position = probability * (len(ordered) - 1)
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def paired_bootstrap_difference(
    first: Sequence[float],
    second: Sequence[float],
    iterations: int = 5000,
    seed: int = 42,
) -> Tuple[float, float, float]:
    """Paired bootstrap CI for mean(first - second)."""
    if len(first) != len(second):
        raise ValueError("Paired samples must have the same length")
    n = len(first)
    if n == 0:
        return (float("nan"), float("nan"), float("nan"))
    differences = [float(a) - float(b) for a, b in zip(first, second)]
    estimate = sum(differences) / n
    try:
        import numpy as np
        array = np.asarray(differences, dtype=float)
        rng_np = np.random.default_rng(seed)
        indices = rng_np.integers(0, n, size=(iterations, n))
        samples = array[indices].mean(axis=1)
        return estimate, float(np.quantile(samples, 0.025)), float(np.quantile(samples, 0.975))
    except ImportError:
        rng = random.Random(seed)
        samples: List[float] = []
        for _ in range(iterations):
            samples.append(sum(differences[rng.randrange(n)] for _j in range(n)) / n)
        return estimate, percentile(samples, 0.025), percentile(samples, 0.975)


def cluster_bootstrap_difference(
    first_by_cluster: Sequence[Sequence[float]],
    second_by_cluster: Sequence[Sequence[float]],
    iterations: int = 5000,
    seed: int = 42,
) -> Tuple[float, float, float]:
    """Cluster bootstrap of a difference in pooled means.

    Clusters are resampled with replacement; all observations inside a sampled
    cluster are retained. This is used when multiple transformed exposures belong
    to the same base case.
    """
    if len(first_by_cluster) != len(second_by_cluster):
        raise ValueError("Cluster collections must have the same length")
    n = len(first_by_cluster)
    if n == 0:
        return (float("nan"), float("nan"), float("nan"))

    def pooled_difference(indices: Iterable[int]) -> float:
        first_values: List[float] = []
        second_values: List[float] = []
        for idx in indices:
            first_values.extend(float(value) for value in first_by_cluster[idx])
            second_values.extend(float(value) for value in second_by_cluster[idx])
        return (sum(first_values) / len(first_values)) - (sum(second_values) / len(second_values))

    estimate = pooled_difference(range(n))
    rng = random.Random(seed)
    samples = [pooled_difference(rng.randrange(n) for _j in range(n)) for _ in range(iterations)]
    return estimate, percentile(samples, 0.025), percentile(samples, 0.975)
