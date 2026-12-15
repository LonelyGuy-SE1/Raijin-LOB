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


def _unpack(x, d):
    mu = x[:d]
    alpha = x[d:d + d * d].reshape(d, d)
    beta = np.full((d, d), x[-1])
    return mu, alpha, beta


def fit_hawkes(times, types, horizon, d=N_TYPES, restarts=None, seed=0):
    """Full-matrix exponential MLE from several starts, then a beta slice."""
    from research import config as C

    restarts = C.N_FIT_RESTARTS if restarts is None else restarts
    counts = np.bincount(types, minlength=d).astype(np.float64)
    rate = np.maximum(counts / max(horizon, 1e-6), 1e-3)
    bounds = [(1e-4, 50.0)] * d + [(0.0, 15.0)] * (d * d) + [(0.2, 40.0)]
    rng = np.random.default_rng(seed)
    starts = [np.concatenate([0.5 * rate, np.diag(0.2 * rate).ravel(), [5.0]])]
    for _ in range(restarts):
        starts.append(np.concatenate([
            rate * rng.uniform(0.2, 0.9, size=d),
            rng.uniform(0.0, 0.4, size=d * d) * float(rate.mean()),
            [float(rng.uniform(1.0, 15.0))],
        ]))
    runs = []
    best = None
    for start in starts:
        result = optimize.minimize(
            lambda x: _penalized(*_unpack(x, d), times, types, horizon),
            start,
            method="L-BFGS-B",
            bounds=bounds,
            options={"maxiter": 40, "ftol": 1e-10},
        )
        mu, alpha, beta = _unpack(result.x, d)
        nll = float(_penalized(mu, alpha, beta, times, types, horizon))
        row = {
            "nll": nll,
            "success": bool(result.success),
            "nit": int(result.nit),
            "beta": float(result.x[-1]),
            "message": str(result.message),
        }
        runs.append(row)
        if best is None or nll < best["nll"]:
            best = {"nll": nll, "mu": mu, "alpha": alpha, "beta": beta, "success": bool(result.success), "nit": int(result.nit)}
    surface = []
    for factor in (0.25, 0.5, 1.0, 2.0, 4.0):
        beta_value = float(np.clip(best["beta"][0, 0] * factor, 0.2, 40.0))
        mu, alpha = best["mu"], best["alpha"]
        beta = np.full((d, d), beta_value)
        surface.append({"beta": beta_value, "nll": float(_penalized(mu, alpha, beta, times, types, horizon))})
    on_bound = int(np.sum(best["alpha"] >= 14.99))
    return {
        "mu": best["mu"],
        "alpha": best["alpha"],
        "beta": best["beta"],
        "nll": float(best["nll"]),
        "form": "full",
        "branching": branching_ratio(best["alpha"], best["beta"]),
        "success": bool(best["success"]),
        "nit": int(best["nit"]),
        "restarts": runs,
        "beta_surface": surface,
        "alpha_on_upper_bound": on_bound,
        "diag_nll": float(best["nll"]),
        "full_nll": float(best["nll"]),
        "success_diag": bool(best["success"]),
        "success_full": bool(best["success"]),
    }


def estimate_state_gate(kinds, bid_size, ask_size, spread):
    """Power-law queue and spread factors from a high/low split of the fit window."""
    kinds = np.asarray(kinds)
    bid_size = np.asarray(bid_size, dtype=np.float64)
    ask_size = np.asarray(ask_size, dtype=np.float64)
    spread = np.asarray(spread, dtype=np.float64)
    n_ref = float(np.median(np.concatenate([bid_size, ask_size])))
    spread_ref = float(np.median(spread))
    n_ref = max(n_ref, 1.0)
    spread_ref = max(spread_ref, 1.0)

    def power(event_mask, size, ref):
        if event_mask.sum() < 50:
            return 0.0
        high = size >= np.median(size)
        # Compare the event share in the high bin with the time share of that bin.
        # A positive power means the event is more common when `size` is large.
        share_event = float(high[event_mask].mean())
        share_time = float(high.mean())
        if share_event <= 0.05 or share_event >= 0.95 or share_time <= 0.05 or share_time >= 0.95:
            return 0.0
        ratio = (share_event / (1.0 - share_event)) / (share_time / (1.0 - share_time))
        q_high = float(size[high].mean())
        q_low = float(size[~high].mean())
        if q_high <= q_low:
            return 0.0
        return float(np.clip(np.log(ratio) / np.log(q_high / q_low), -1.0, 1.0))

    cancel_power = 0.5 * (
        power(kinds == 2, bid_size, n_ref) + power(kinds == 3, ask_size, n_ref)
    )
    limit_power = -0.5 * (
        power(kinds == 0, bid_size, n_ref) + power(kinds == 1, ask_size, n_ref)
    )
    market_power = -0.5 * (
        power(kinds == 4, ask_size, n_ref) + power(kinds == 5, bid_size, n_ref)
    )
    spread_power = 0.5 * (
        power(kinds == 0, spread, spread_ref) + power(kinds == 1, spread, spread_ref)
    )
    return {
        "n_ref": n_ref,
        "spread_ref": spread_ref,
        "cancel_power": float(cancel_power),
        "limit_power": float(max(limit_power, 0.0)),
        "market_power": float(max(market_power, 0.0)),
        "spread_power": float(spread_power),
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
