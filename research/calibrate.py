"""Exponential-Hawkes MLE, time-rescaling diagnostics, and stylized-fact paths."""

import numpy as np
from numba import njit
from scipy import optimize, stats

from research.flow import N_TYPES, branching_ratio, default_marks
from research.flow import Marks


@njit(cache=True)
def _score(mu, alpha, beta, times, types, burn, T):
    d = mu.shape[0]
    state = np.zeros((d, d))
    ll = 0.0
    comp = 0.0
    n = times.shape[0]
    n_test = n - burn
    increments = np.empty(n_test)
    cursor = 0
    t_prev = 0.0
    for index in range(n):
        dt = times[index] - t_prev
        integ = 0.0
        for i in range(d):
            piece = mu[i] * dt
            for j in range(d):
                beta_ij = beta[i, j]
                s = state[i, j]
                if beta_ij > 1e-8:
                    decay = np.exp(-beta_ij * dt)
                    piece += alpha[i, j] * s * (1.0 - decay) / beta_ij
                    state[i, j] = s * decay
                else:
                    piece += alpha[i, j] * s * dt
            integ += piece
        if index >= burn:
            comp += integ
            increments[cursor] = integ
            cursor += 1
        kind = types[index]
        lam = mu[kind]
        for j in range(d):
            lam += alpha[kind, j] * state[kind, j]
        if index >= burn:
            if lam < 1e-300:
                return 1e12, increments
            ll += np.log(lam)
        for i in range(d):
            state[i, kind] += 1.0
        t_prev = times[index]
    dt = T - t_prev
    if dt > 0.0 and burn < n:
        for i in range(d):
            piece = mu[i] * dt
            for j in range(d):
                beta_ij = beta[i, j]
                s = state[i, j]
                if beta_ij > 1e-8:
                    piece += alpha[i, j] * s * (1.0 - np.exp(-beta_ij * dt)) / beta_ij
                else:
                    piece += alpha[i, j] * s * dt
            comp += piece
    return -ll + comp, increments


def nll_and_increments(mu, alpha, beta, times, types, burn, horizon):
    value, increments = _score(
        np.ascontiguousarray(mu, dtype=np.float64),
        np.ascontiguousarray(alpha, dtype=np.float64),
        np.ascontiguousarray(beta, dtype=np.float64),
        np.ascontiguousarray(times, dtype=np.float64),
        np.ascontiguousarray(types, dtype=np.int64),
        int(burn),
        float(horizon),
    )
    return float(value), increments


def poisson_nll(mu, counts, horizon):
    mu = np.asarray(mu, dtype=np.float64)
    counts = np.asarray(counts, dtype=np.float64)
    return float(-np.sum(counts * np.log(mu) - mu * horizon))


def _penalized(mu, alpha, beta, times, types, horizon):
    rho = branching_ratio(alpha, beta)
    penalty = 0.0 if rho < 0.95 else 1.0e4 * (rho - 0.95) ** 2
    value, _ = nll_and_increments(mu, alpha, beta, times, types, 0, horizon)
    if not np.isfinite(value):
        return 1e12
    return value + penalty


def fit_hawkes(times, types, horizon, d=N_TYPES):
    """Two-stage MLE: diagonal exponential kernel, then a full alpha matrix."""
    counts = np.bincount(types, minlength=d).astype(np.float64)
    rate = np.maximum(counts / horizon, 1e-3)

    def objective_diag(x):
        mu = x[:d]
        diag = x[d:2 * d]
        beta = np.full((d, d), x[-1])
        alpha = np.diag(diag)
        return _penalized(mu, alpha, beta, times, types, horizon)

    x0 = np.concatenate([0.6 * rate, 0.15 * rate, [8.0]])
    bounds = [(1e-4, 200.0)] * d + [(0.0, 80.0)] * d + [(0.05, 400.0)]
    diag = optimize.minimize(objective_diag, x0, method="L-BFGS-B", bounds=bounds, options={"maxiter": 30})

    def unpack_full(x):
        mu = x[:d]
        alpha = x[d:d + d * d].reshape(d, d)
        beta = np.full((d, d), x[-1])
        return mu, alpha, beta

    alpha0 = np.diag(diag.x[d:2 * d])
    full0 = np.concatenate([diag.x[:d], alpha0.ravel(), diag.x[-1:]])

    def objective_full(x):
        mu, alpha, beta = unpack_full(x)
        return _penalized(mu, alpha, beta, times, types, horizon)

    bounds = [(1e-4, 200.0)] * d + [(0.0, 80.0)] * (d * d) + [(0.05, 400.0)]
    full = optimize.minimize(objective_full, full0, method="L-BFGS-B", bounds=bounds, options={"maxiter": 25})
    mu_d, alpha_d, beta_d = diag.x[:d], np.diag(diag.x[d:2 * d]), np.full((d, d), diag.x[-1])
    mu_f, alpha_f, beta_f = unpack_full(full.x)
    nll_d = _penalized(mu_d, alpha_d, beta_d, times, types, horizon)
    nll_f = _penalized(mu_f, alpha_f, beta_f, times, types, horizon)
    if nll_f <= nll_d:
        chosen, tag, nll = (mu_f, alpha_f, beta_f), "full", nll_f
    else:
        chosen, tag, nll = (mu_d, alpha_d, beta_d), "diagonal", nll_d
    mu, alpha, beta = chosen
    return {
        "mu": mu,
        "alpha": alpha,
        "beta": beta,
        "nll": float(nll),
        "form": tag,
        "branching": branching_ratio(alpha, beta),
        "diag_nll": float(nll_d),
        "full_nll": float(nll_f),
        "success_diag": bool(diag.success),
        "success_full": bool(full.success),
    }


def ks_exponential(increments):
    sample = np.asarray(increments, dtype=np.float64)
    sample = sample[np.isfinite(sample) & (sample >= 0)]
    stat, pvalue = stats.kstest(sample, "expon", args=(0, 1))
    return {"ks": float(stat), "p": float(pvalue), "n": int(sample.size), "mean": float(sample.mean())}


def fit_marks(window):
    from research.data import depth_histogram

    limit_depths, cancel_depths, sizes = depth_histogram(window)
    if not sizes:
        return default_marks()
    limit = []
    cancel = []
    for side in range(2):
        limit.append(np.asarray(limit_depths[side] or [0], dtype=np.int32))
        cancel.append(np.asarray(cancel_depths[side] or [0], dtype=np.int32))
    return Marks(limit, cancel, np.asarray(sizes, dtype=np.int32))
