"""Mean confidence intervals, paired bootstrap tests, and Holm adjustment."""

import numpy as np
from scipy import stats

from research import config as C


def finite(values):
    array = np.asarray(values, dtype=np.float64)
    return array[np.isfinite(array)]


def mean_ci(values):
    array = finite(values)
    n = int(array.size)
    if n == 0:
        return {"n": 0, "mean": None, "std": None, "lo": None, "hi": None}
    mean = float(array.mean())
    if n == 1:
        return {"n": 1, "mean": mean, "std": 0.0, "lo": None, "hi": None}
    std = float(array.std(ddof=1))
    crit = float(stats.t.ppf(0.975, n - 1))
    half = crit * std / np.sqrt(n)
    return {"n": n, "mean": mean, "std": std, "lo": mean - half, "hi": mean + half}


def _bootstrap_p(diff, rng):
    if diff.size == 0:
        return {"diff": None, "lo": None, "hi": None, "p_bootstrap": 1.0}
    if diff.size == 1:
        observed = float(diff[0])
        return {"diff": observed, "lo": None, "hi": None, "p_bootstrap": 1.0}
    observed = float(diff.mean())
    centered = diff - observed
    n = diff.size
    extreme = 0
    means = np.empty(C.BOOTSTRAP, dtype=np.float64)
    for i in range(C.BOOTSTRAP):
        draw = centered[rng.integers(0, n, n)].mean()
        means[i] = draw + observed
        if abs(draw) >= abs(observed):
            extreme += 1
    lo, hi = np.quantile(means, [0.025, 0.975])
    return {
        "diff": observed,
        "lo": float(lo),
        "hi": float(hi),
        "p_bootstrap": float(extreme / C.BOOTSTRAP),
    }


def paired_t_test(left, right):
    """Primary comparison: paired t-test, Student interval, Cohen dz."""
    a = np.asarray(left, dtype=np.float64)
    b = np.asarray(right, dtype=np.float64)
    mask = np.isfinite(a) & np.isfinite(b)
    a, b = a[mask], b[mask]
    n = int(a.size)
    if n == 0:
        return {"diff": None, "n": 0, "p_t": 1.0, "cohen_dz": None, "lo": None, "hi": None}
    diff = a - b
    mean = float(diff.mean())
    if n < 2 or float(diff.std(ddof=1)) == 0.0:
        return {"diff": mean, "n": n, "p_t": 1.0, "cohen_dz": None, "lo": None, "hi": None}
    std = float(diff.std(ddof=1))
    crit = float(stats.t.ppf(0.975, n - 1))
    half = crit * std / np.sqrt(n)
    pvalue = float(stats.ttest_rel(a, b).pvalue)
    return {
        "diff": mean,
        "n": n,
        "p_t": pvalue,
        "cohen_dz": float(mean / std),
        "lo": mean - half,
        "hi": mean + half,
    }


def paired_test(left, right, rng=None):
    a = np.asarray(left, dtype=np.float64)
    b = np.asarray(right, dtype=np.float64)
    mask = np.isfinite(a) & np.isfinite(b)
    a, b = a[mask], b[mask]
    out = _bootstrap_p(a - b, rng)
    if a.size < 2:
        out.update({"n": int(a.size), "p_paired_t": 1.0, "p_welch": 1.0, "cohen_dz": None})
        return out
    rel = stats.ttest_rel(a, b)
    welch = stats.ttest_ind(a, b, equal_var=False)
    std = float((a - b).std(ddof=1)) if a.size > 1 else float("nan")
    out.update({
        "n": int(a.size),
        "p_paired_t": float(rel.pvalue),
        "p_welch": float(welch.pvalue),
        "cohen_dz": float(out["diff"] / std) if std > 0 else None,
    })
    return out


def one_sample(values, anchor, rng):
    array = finite(values)
    out = _bootstrap_p(array - float(anchor), rng)
    if array.size < 2:
        out.update({"n": int(array.size), "anchor": float(anchor), "p_paired_t": 1.0, "p_welch": 1.0, "cohen_dz": None})
        return out
    test = stats.ttest_1samp(array, float(anchor))
    welch = stats.ttest_ind(array, np.full(array.size, float(anchor)), equal_var=False)
    std = float(array.std(ddof=1)) if array.size > 1 else float("nan")
    out.update({
        "n": int(array.size),
        "anchor": float(anchor),
        "p_paired_t": float(test.pvalue),
        "p_welch": float(welch.pvalue) if array.size > 1 else None,
        "cohen_dz": float(out["diff"] / std) if std > 0 else None,
    })
    return out


def holm(pvalues):
    pvalues = np.asarray(pvalues, dtype=np.float64)
    order = np.argsort(pvalues)
    adjusted = np.empty(pvalues.size, dtype=np.float64)
    running = 0.0
    m = pvalues.size
    for rank, index in enumerate(order):
        value = min(1.0, (m - rank) * pvalues[index])
        running = max(running, value)
        adjusted[index] = running
    return adjusted
