import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from scipy import stats as scipy_stats  # type: ignore[import-untyped]

StatName = Literal["mean", "median", "p50", "p95", "p99"]
StatFn = Callable[[NDArray[np.float64]], float]


@dataclass(frozen=True)
class BootstrapCI:
    estimate: float
    ci_low: float
    ci_high: float


@dataclass(frozen=True)
class McNemarResult:
    b: int  # a correct, b wrong
    c: int  # a wrong, b correct
    pvalue: float


@dataclass(frozen=True)
class NonInferiorityResult:
    diff: float
    ci_low_one_sided: float
    ci_high_one_sided: float
    margin: float
    non_inferior: bool
    clearly_violated: bool


@dataclass(frozen=True)
class SpearmanResult:
    rho: float
    pvalue: float


def _resolve_stat_fn(stat: StatName | StatFn) -> StatFn:
    if callable(stat):
        return stat
    if stat == "mean":
        return lambda x: float(np.mean(x))
    if stat in {"median", "p50"}:
        return lambda x: float(np.percentile(x, 50.0))
    if stat == "p95":
        return lambda x: float(np.percentile(x, 95.0))
    if stat == "p99":
        return lambda x: float(np.percentile(x, 99.0))
    raise ValueError(f"Unsupported statistic {stat!r}.")


def _vectorized_stat(samples: NDArray[np.float64], stat: StatName | StatFn) -> NDArray[np.float64]:
    if callable(stat):
        return np.array([stat(row) for row in samples], dtype=np.float64)
    if stat == "mean":
        return np.asarray(np.mean(samples, axis=1), dtype=np.float64)
    if stat in {"median", "p50"}:
        return np.asarray(np.percentile(samples, 50.0, axis=1), dtype=np.float64)
    if stat == "p95":
        return np.asarray(np.percentile(samples, 95.0, axis=1), dtype=np.float64)
    if stat == "p99":
        return np.asarray(np.percentile(samples, 99.0, axis=1), dtype=np.float64)
    raise ValueError(f"Unsupported statistic {stat!r}.")


def bootstrap_ci(
    values: Sequence[float | int | bool],
    *,
    stat: StatName | StatFn = "mean",
    n_resamples: int = 10_000,
    ci: float = 0.95,
    seed: int = 1234,
) -> BootstrapCI:
    """Percentile bootstrap confidence interval over a 1-D sample with fixed seed."""
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        raise ValueError("values must not be empty.")
    if not (0.0 < ci < 1.0):
        raise ValueError("ci must be strictly between 0 and 1.")

    estimate = _resolve_stat_fn(stat)(arr)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, arr.size, size=(n_resamples, arr.size))
    boot = _vectorized_stat(arr[idx], stat)

    alpha = 1.0 - ci
    low, high = np.percentile(boot, [100.0 * alpha / 2.0, 100.0 * (1.0 - alpha / 2.0)])
    return BootstrapCI(estimate=estimate, ci_low=float(low), ci_high=float(high))


def mcnemar_exact(
    a_correct: Sequence[bool | int],
    b_correct: Sequence[bool | int],
) -> McNemarResult:
    """Exact two-sided McNemar test on paired binary accuracy outcomes."""
    if len(a_correct) != len(b_correct):
        raise ValueError("a_correct and b_correct must have the same length.")
    b = 0
    c = 0
    for a_val, b_val in zip(a_correct, b_correct, strict=True):
        a_bool = bool(a_val)
        b_bool = bool(b_val)
        if a_bool and not b_bool:
            b += 1
        elif not a_bool and b_bool:
            c += 1

    n_disc = b + c
    if n_disc == 0:
        return McNemarResult(b=0, c=0, pvalue=1.0)
    res = scipy_stats.binomtest(min(b, c), n_disc, 0.5, alternative="two-sided")
    return McNemarResult(b=b, c=c, pvalue=float(res.pvalue))


def paired_bootstrap_diff(
    a: Sequence[float | int | bool],
    b: Sequence[float | int | bool],
    *,
    stat: StatName | StatFn = "mean",
    n_resamples: int = 10_000,
    ci: float = 0.95,
    seed: int = 1234,
) -> BootstrapCI:
    """Paired percentile bootstrap CI for stat(a) - stat(b) resampling identical task indices."""
    arr_a = np.asarray(a, dtype=np.float64)
    arr_b = np.asarray(b, dtype=np.float64)
    if arr_a.size == 0 or arr_a.size != arr_b.size:
        raise ValueError("a and b must be non-empty sequences of equal length.")

    stat_fn = _resolve_stat_fn(stat)
    estimate = stat_fn(arr_a) - stat_fn(arr_b)

    rng = np.random.default_rng(seed)
    idx = rng.integers(0, arr_a.size, size=(n_resamples, arr_a.size))
    boot_diffs = _vectorized_stat(arr_a[idx], stat) - _vectorized_stat(arr_b[idx], stat)

    alpha = 1.0 - ci
    low, high = np.percentile(boot_diffs, [100.0 * alpha / 2.0, 100.0 * (1.0 - alpha / 2.0)])
    return BootstrapCI(estimate=estimate, ci_low=float(low), ci_high=float(high))


def paired_bootstrap_cost_reduction(
    cascade_costs: Sequence[float],
    baseline_costs: Sequence[float],
    *,
    n_resamples: int = 10_000,
    ci: float = 0.95,
    seed: int = 1234,
) -> BootstrapCI:
    """Paired bootstrap CI for relative cost reduction: 1 - mean(cascade) / mean(baseline)."""
    arr_c = np.asarray(cascade_costs, dtype=np.float64)
    arr_b = np.asarray(baseline_costs, dtype=np.float64)
    if arr_c.size == 0 or arr_c.size != arr_b.size:
        raise ValueError("cascade_costs and baseline_costs must be non-empty and equal length.")
    base_mean = float(np.mean(arr_b))
    if base_mean <= 0.0:
        raise ValueError("baseline_costs mean must be strictly positive.")

    estimate = 1.0 - float(np.mean(arr_c)) / base_mean
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, arr_c.size, size=(n_resamples, arr_c.size))
    boot_c = np.mean(arr_c[idx], axis=1)
    boot_b = np.mean(arr_b[idx], axis=1)
    valid = boot_b > 0.0
    if not np.any(valid):
        raise ValueError("No bootstrap resamples had positive baseline mean.")
    boot_red = 1.0 - boot_c[valid] / boot_b[valid]

    alpha = 1.0 - ci
    low, high = np.percentile(boot_red, [100.0 * alpha / 2.0, 100.0 * (1.0 - alpha / 2.0)])
    return BootstrapCI(estimate=estimate, ci_low=float(low), ci_high=float(high))


def non_inferiority_test(
    candidate_correct: Sequence[bool | int],
    baseline_correct: Sequence[bool | int],
    *,
    margin: float = 0.02,
    alpha: float = 0.05,
    n_resamples: int = 10_000,
    seed: int = 1234,
) -> NonInferiorityResult:
    """One-sided paired bootstrap non-inferiority test for d = acc(candidate) - acc(baseline).

    Non-inferior iff the lower bound of the one-sided (1 - alpha) CI of d exceeds -margin.
    """
    arr_c = np.asarray(candidate_correct, dtype=np.float64)
    arr_b = np.asarray(baseline_correct, dtype=np.float64)
    if arr_c.size == 0 or arr_c.size != arr_b.size:
        raise ValueError("candidate_correct and baseline_correct must be non-empty equal length.")
    if margin < 0.0:
        raise ValueError("margin must be non-negative.")

    diffs = arr_c - arr_b
    estimate = float(np.mean(diffs))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, diffs.size, size=(n_resamples, diffs.size))
    boot_means = np.mean(diffs[idx], axis=1)

    low_one_sided = float(np.percentile(boot_means, 100.0 * alpha))
    high_one_sided = float(np.percentile(boot_means, 100.0 * (1.0 - alpha)))
    return NonInferiorityResult(
        diff=estimate,
        ci_low_one_sided=low_one_sided,
        ci_high_one_sided=high_one_sided,
        margin=margin,
        non_inferior=low_one_sided > -margin,
        clearly_violated=high_one_sided < -margin,
    )


def holm_correction(pvalues: Sequence[float]) -> list[float]:
    """Holm-Bonferroni step-down adjusted p-values preserving input order."""
    m = len(pvalues)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: pvalues[i])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, orig_idx in enumerate(order):
        scaled = (m - rank) * float(pvalues[orig_idx])
        running_max = max(running_max, scaled)
        adjusted[orig_idx] = min(1.0, running_max)
    return adjusted


def spearman_correlation(
    x: Sequence[float | int],
    y: Sequence[float | int],
) -> SpearmanResult:
    """Spearman rank correlation coefficient and two-sided p-value."""
    if len(x) != len(y) or len(x) < 2:
        raise ValueError("x and y must have equal length >= 2.")
    arr_x = np.asarray(x, dtype=np.float64)
    arr_y = np.asarray(y, dtype=np.float64)
    if np.all(arr_x == arr_x[0]) or np.all(arr_y == arr_y[0]):
        return SpearmanResult(rho=0.0, pvalue=1.0)
    res = scipy_stats.spearmanr(arr_x, arr_y)
    rho = float(res.statistic)
    pval = float(res.pvalue)
    if math.isnan(rho) or math.isnan(pval):
        return SpearmanResult(rho=0.0, pvalue=1.0)
    return SpearmanResult(rho=rho, pvalue=pval)


def compute_auroc(
    y_true: Sequence[bool | int],
    scores: Sequence[float],
) -> float:
    """Exact AUROC via Mann-Whitney U with average-rank tie handling."""
    if len(y_true) != len(scores) or len(y_true) == 0:
        raise ValueError("y_true and scores must be non-empty and equal length.")
    y = np.asarray([1 if bool(v) else 0 for v in y_true], dtype=np.int64)
    s = np.asarray(scores, dtype=np.float64)
    n_pos = int(np.sum(y == 1))
    n_neg = int(np.sum(y == 0))
    if n_pos == 0 or n_neg == 0:
        raise ValueError("AUROC requires both positive and negative examples.")
    ranks = np.asarray(scipy_stats.rankdata(s, method="average"), dtype=np.float64)
    rank_sum_pos = float(np.sum(ranks[y == 1]))
    u_stat = rank_sum_pos - (n_pos * (n_pos + 1)) / 2.0
    return u_stat / (n_pos * n_neg)


def required_paired_sample_size(
    disc_rate: float,
    margin: float = 0.02,
    *,
    alpha: float = 0.05,
    power: float = 0.80,
) -> int:
    """Required paired sample size n ≈ disc * (z_alpha + z_beta)^2 / margin^2."""
    if margin <= 0.0:
        raise ValueError("margin must be positive.")
    if not 0.0 <= disc_rate <= 1.0:
        raise ValueError("disc_rate must be in [0, 1].")
    if disc_rate == 0.0:
        return 0
    z_alpha = float(scipy_stats.norm.ppf(1.0 - alpha))
    z_beta = float(scipy_stats.norm.ppf(power))
    return int(math.ceil(disc_rate * ((z_alpha + z_beta) ** 2) / (margin**2)))
