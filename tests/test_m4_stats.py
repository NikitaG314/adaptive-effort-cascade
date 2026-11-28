import math

import pytest

from aec.stats import (
    bootstrap_ci,
    compute_auroc,
    holm_correction,
    mcnemar_exact,
    non_inferiority_test,
    paired_bootstrap_cost_reduction,
    paired_bootstrap_diff,
    spearman_correlation,
)


def test_bootstrap_ci_reproducible_and_known_bounds() -> None:
    # Constant array collapses CI to the point estimate
    const = bootstrap_ci([5.0] * 20, stat="mean", n_resamples=500, seed=7)
    assert const.estimate == pytest.approx(5.0)
    assert const.ci_low == pytest.approx(5.0)
    assert const.ci_high == pytest.approx(5.0)

    # Known symmetric sample: [0, 1] * 50 -> mean 0.5, SE ~ 0.05, 95% CI ~ [0.40, 0.60]
    vals = [0.0, 1.0] * 50
    r1 = bootstrap_ci(vals, stat="mean", n_resamples=5000, seed=42)
    r2 = bootstrap_ci(vals, stat="mean", n_resamples=5000, seed=42)
    assert r1 == r2
    assert r1.estimate == pytest.approx(0.5)
    assert 0.37 <= r1.ci_low <= 0.43
    assert 0.57 <= r1.ci_high <= 0.63

    # p95 on 1..100
    p95 = bootstrap_ci(list(range(1, 101)), stat="p95", n_resamples=1000, seed=42)
    assert p95.estimate == pytest.approx(95.05)
    assert p95.ci_low <= p95.estimate <= p95.ci_high


def test_mcnemar_exact_known_pvalues() -> None:
    # b=10, c=0 -> exact two-sided binomial p = 2 * (0.5^10) = 2/1024
    a = [1] * 10 + [1] * 5 + [0] * 5
    b = [0] * 10 + [1] * 5 + [0] * 5
    res = mcnemar_exact(a, b)
    assert res.b == 10
    assert res.c == 0
    assert res.pvalue == pytest.approx(2.0 / 1024.0)

    # Identical outcomes -> b=0, c=0, p=1.0
    tie = mcnemar_exact([1, 0, 1, 0], [1, 0, 1, 0])
    assert tie.b == 0 and tie.c == 0 and tie.pvalue == 1.0

    # Symmetric discordant pairs b=4, c=4 -> p=1.0
    sym = mcnemar_exact([1, 1, 1, 1, 0, 0, 0, 0], [0, 0, 0, 0, 1, 1, 1, 1])
    assert sym.b == 4 and sym.c == 4 and sym.pvalue == pytest.approx(1.0)


def test_paired_bootstrap_diff_and_cost_reduction() -> None:
    # Exact constant paired difference of -2.0 on every task -> zero variance CI
    a = [1.0, 2.0, 3.0, 4.0, 5.0]
    b = [3.0, 4.0, 5.0, 6.0, 7.0]
    diff = paired_bootstrap_diff(a, b, stat="mean", n_resamples=1000, seed=1)
    assert diff.estimate == pytest.approx(-2.0)
    assert diff.ci_low == pytest.approx(-2.0)
    assert diff.ci_high == pytest.approx(-2.0)

    # Exact 60% cost reduction on every task: cascade = 0.4 * baseline
    base = [1.0, 2.0, 3.0, 4.0] * 10
    casc = [0.4 * x for x in base]
    red = paired_bootstrap_cost_reduction(casc, base, n_resamples=1000, seed=1)
    assert red.estimate == pytest.approx(0.6)
    assert red.ci_low == pytest.approx(0.6)
    assert red.ci_high == pytest.approx(0.6)


def test_non_inferiority_one_sided() -> None:
    # Identical accuracy on 500 tasks -> diff=0, lower bound=0 > -0.02 -> non-inferior
    same = [1] * 400 + [0] * 100
    ni_same = non_inferiority_test(same, same, margin=0.02, alpha=0.05, n_resamples=2000, seed=12)
    assert ni_same.diff == pytest.approx(0.0)
    assert ni_same.non_inferior is True
    assert ni_same.clearly_violated is False

    # Candidate is 10 pp worse on 500 tasks -> clearly violates -2 pp margin
    base = [1] * 400 + [0] * 100
    cand = [1] * 350 + [0] * 150
    ni_bad = non_inferiority_test(cand, base, margin=0.02, alpha=0.05, n_resamples=2000, seed=12)
    assert ni_bad.diff == pytest.approx(-0.10)
    assert ni_bad.non_inferior is False
    assert ni_bad.clearly_violated is True

    # Small negative diff (-0.015) with small n=200 -> inconclusive (not non-inferior, not violated)
    base_sm = [1] * 160 + [0] * 40
    cand_sm = [1] * 157 + [0] * 43
    ni_inc = non_inferiority_test(
        cand_sm, base_sm, margin=0.02, alpha=0.05, n_resamples=3000, seed=12
    )
    assert ni_inc.diff == pytest.approx(-0.015)
    assert ni_inc.non_inferior is False
    assert ni_inc.clearly_violated is False


def test_holm_correction_known_values() -> None:
    # Raw: [0.01, 0.04, 0.03, 0.005]
    # Sorted: 0.005 (*4=0.02), 0.01 (*3=0.03), 0.03 (*2=0.06), 0.04 (*1=0.04 -> max=0.06)
    adj = holm_correction([0.01, 0.04, 0.03, 0.005])
    assert adj == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert holm_correction([]) == []
    # Clamped at 1.0
    assert holm_correction([0.6, 0.8]) == pytest.approx([1.0, 1.0])


def test_spearman_correlation_known_values() -> None:
    # Perfect negative monotonic relationship (H5: difficulty rank vs L0 pass rate)
    neg = spearman_correlation([1, 2, 3, 4, 5], [0.95, 0.80, 0.60, 0.40, 0.10])
    assert neg.rho == pytest.approx(-1.0)
    assert neg.pvalue < 0.01

    # Perfect positive
    pos = spearman_correlation([1, 2, 3, 4], [10, 20, 30, 40])
    assert pos.rho == pytest.approx(1.0)

    # Constant input safely returns rho=0, p=1
    const = spearman_correlation([1, 2, 3, 4], [5, 5, 5, 5])
    assert const.rho == 0.0 and const.pvalue == 1.0


def test_compute_auroc_exact_and_ties() -> None:
    # Perfect separation
    assert compute_auroc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]) == pytest.approx(1.0)
    # Reversed
    assert compute_auroc([1, 1, 0, 0], [0.1, 0.2, 0.8, 0.9]) == pytest.approx(0.0)
    # All ties -> 0.5
    assert compute_auroc([0, 1, 0, 1], [0.5, 0.5, 0.5, 0.5]) == pytest.approx(0.5)
    # Known hand calculation: y=[0, 1, 0, 1], scores=[0.1, 0.4, 0.35, 0.8]
    # Pairs (pos, neg): (0.4>0.1, 0.4>0.35, 0.8>0.1, 0.8>0.35) -> 4/4 = 1.0
    assert compute_auroc([0, 1, 0, 1], [0.1, 0.4, 0.35, 0.8]) == pytest.approx(1.0)
    # Known partial overlap: y=[0, 1, 0, 1], scores=[0.1, 0.35, 0.4, 0.8]
    # Pairs: (0.35>0.1: 1, 0.35<0.4: 0, 0.8>0.1: 1, 0.8>0.4: 1) -> 3/4 = 0.75
    assert compute_auroc([0, 1, 0, 1], [0.1, 0.35, 0.4, 0.8]) == pytest.approx(0.75)
    # Known tie between one pos and one neg: y=[0, 1, 0, 1], scores=[0.1, 0.4, 0.4, 0.8]
    # Pairs: (0.4>0.1: 1, 0.4==0.4: 0.5, 0.8>0.1: 1, 0.8>0.4: 1) -> 3.5/4 = 0.875
    assert compute_auroc([0, 1, 0, 1], [0.1, 0.4, 0.4, 0.8]) == pytest.approx(0.875)

    with pytest.raises(ValueError, match="both positive and negative"):
        compute_auroc([1, 1, 1], [0.2, 0.5, 0.9])
    assert not math.isnan(compute_auroc([0, 1], [0.3, 0.7]))
