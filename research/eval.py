"""Train, evaluate, and compare the pre-registered hypotheses."""

import time

import numpy as np
import torch
from scipy import stats

from research import config as C
from research.agents import FeatureAgent, gk_encode, identity_encode, train_ppo
from research.baselines import (
    Scripted, as_grid, avellaneda_stoikov, fixed_spread, hold, join_touch, lin_grid, linear_inventory,
)
from research.book import Book
from research.env import MarketMakingEnv
from research.features import N_ACTIONS, OBS_DIM, join_action
from research.flow import ExpHawkes, Flow, branching_ratio, poisson_kernel
from research.jepa import Planner, latent_encode, latent_stats, train_ae, train_jepa
from research.stats import holm, mean_ci, one_sample, paired_test


def episode_seed(base, rep):
    return int(base) * 10 + int(rep)


def run_episode(env, agent, seed):
    obs, _info = env.reset(seed=seed)
    agent.reset(obs)
    done = False
    while not done:
        _obs, _reward, terminated, truncated, info = env.step(agent.act(env.context()))
        done = terminated or truncated
    pnls = np.asarray(env.wealth_steps, dtype=np.float64)
    std = float(pnls.std()) if pnls.size else 0.0
    return {
        "wealth": float(info["wealth"]),
        "return": float(np.sum(env.rewards)),
        "sharpe": None if std < 1e-8 else float(pnls.mean() / std),
        "filled": float(info["filled"]),
        "fill_rate": float(info["filled"] / max(env.episode_steps, 1)),
        "mean_abs_inv": float(np.mean(np.abs(env.inv_trace))) if env.inv_trace else 0.0,
        "end_inv": int(env.inv_trace[-1]) if env.inv_trace else 0,
        "capacity_rejects": int(info["capacity_rejects"]),
        "replenish": int(info["replenish"]),
        "events": int(info["events"]),
        "rejected_cancels": int(info["rejected_cancels"]),
    }


def _merge(parts):
    merged = {}
    for key in parts[0]:
        values = [part[key] for part in parts if part[key] is not None]
        merged[key] = float(np.mean(values)) if values else None
    return merged


def score_scripted(agent, kernel, marks, reps, **env_kw):
    rows = []
    for seed in C.EVAL_SEEDS:
        parts = []
        for rep in range(reps):
            env = MarketMakingEnv(kernel, marks, seed=episode_seed(seed, rep), **env_kw)
            parts.append(run_episode(env, agent, episode_seed(seed, rep)))
        rows.append(_merge(parts))
    return rows


def score_trained(agents, kernel, marks, reps, **env_kw):
    rows = []
    for index, seed in enumerate(C.EVAL_SEEDS):
        parts = []
        for rep in range(reps):
            env = MarketMakingEnv(kernel, marks, seed=episode_seed(seed, rep), **env_kw)
            parts.append(run_episode(env, agents[index], episode_seed(seed, rep)))
        rows.append(_merge(parts))
    return rows


def score_agent(agent, kernel, marks, seeds, reps, **env_kw):
    rows = []
    for seed in seeds:
        parts = []
        for rep in range(reps):
            env = MarketMakingEnv(kernel, marks, seed=episode_seed(seed, rep), **env_kw)
            parts.append(run_episode(env, agent, episode_seed(seed, rep)))
        merged = {}
        for key in parts[0]:
            values = [part[key] for part in parts if part[key] is not None]
            merged[key] = float(np.mean(values)) if values else None
        rows.append(merged)
    return rows


def column(rows, key):
    return [row[key] for row in rows]


def tune(factory, grid, kernel, marks):
    table = []
    best, best_score = None, -1e18
    for params in grid:
        agent = Scripted(factory(*params), "tune")
        scores = []
        for seed in C.AS_TUNE_SEEDS:
            env = MarketMakingEnv(kernel, marks, seed=seed)
            scores.append(run_episode(env, agent, seed)["wealth"])
        mean = float(np.mean(scores))
        table.append({"params": list(params), "train_wealth": mean})
        if mean > best_score:
            best, best_score = params, mean
    return best, table


def collect(kernel, marks, seeds, steps):
    trajs = []
    for seed in seeds:
        env = MarketMakingEnv(kernel, marks, seed=seed, episode_steps=steps)
        obs, info = env.reset(seed=seed)
        rng = np.random.default_rng(C.MASTER_SEED + seed)
        rows = []
        for _ in range(steps):
            action = int(rng.integers(N_ACTIONS)) if rng.random() < 0.5 else join_action()
            mid_before = info["mid"]
            filled_before = info["filled"]
            _obs, reward, terminated, truncated, info = env.step(action)
            rows.append({
                "obs": np.asarray(obs, dtype=np.float32),
                "action": action,
                "reward": float(reward),
                "fill": float(info["filled"] - filled_before),
                "ahead": float(info["ahead_bid"]),
                "mid": float(info["mid"]),
                "mid_before": float(mid_before),
            })
            obs = _obs
            if terminated or truncated:
                break
        trajs.append(rows)
    return trajs


def supervised_arrays(trajs, horizon):
    context, future, actions, fills, aheads, dmids, rewards = [], [], [], [], [], [], []
    width = C.JEPA_WINDOW
    for rows in trajs:
        obs = np.stack([row["obs"] for row in rows])
        n = len(rows)
        for t in range(width - 1, n - horizon):
            context.append(obs[t - width + 1:t + 1].reshape(-1))
            future.append(obs[t + horizon - width + 1:t + horizon + 1].reshape(-1))
            actions.append(rows[t]["action"])
            fills.append(1.0 if any(rows[t + k]["fill"] > 0 for k in range(horizon)) else 0.0)
            aheads.append(rows[t + horizon - 1]["ahead"])
            dmids.append(rows[t + horizon - 1]["mid"] - rows[t]["mid_before"])
            rewards.append(sum(rows[t + k]["reward"] for k in range(horizon)))
    return {
        "context": np.asarray(context, dtype=np.float32),
        "future": np.asarray(future, dtype=np.float32),
        "action": np.asarray(actions, dtype=np.int64),
        "fill": np.asarray(fills, dtype=np.float64),
        "ahead": np.asarray(aheads, dtype=np.float64),
        "dmid": np.asarray(dmids, dtype=np.float64),
        "reward": np.asarray(rewards, dtype=np.float64),
    }


def _design(x, actions=None):
    if actions is not None:
        one = np.zeros((len(actions), N_ACTIONS), dtype=np.float64)
        one[np.arange(len(actions)), actions] = 1.0
        x = np.concatenate([x, one], axis=1)
    return np.concatenate([x, np.ones((x.shape[0], 1))], axis=1)


def fit_ridge(x, y, l2=1e-2):
    gram = x.T @ x + l2 * np.eye(x.shape[1])
    return np.linalg.solve(gram, x.T @ y)


def fit_logistic(x, y, steps=200, lr=0.3, l2=1e-2):
    w = np.zeros(x.shape[1])
    for _ in range(steps):
        z = np.clip(x @ w, -20, 20)
        prob = 1.0 / (1.0 + np.exp(-z))
        grad = x.T @ (prob - y) / len(y) + l2 * w
        w -= lr * grad
    return w


def r2_score(y, pred):
    total = float(np.sum((y - y.mean()) ** 2))
    if total <= 1e-12:
        return None
    return float(1.0 - np.sum((y - pred) ** 2) / total)


def auc_score(y, score):
    y = np.asarray(y)
    if y.min() == y.max():
        return None
    ranks = stats.rankdata(score)
    n_pos = float((y == 1).sum())
    n_neg = float((y == 0).sum())
    return float((ranks[y == 1].sum() - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg))


def _embed(module, windows):
    with torch.no_grad():
        return module(torch.tensor(windows, dtype=torch.float32)).numpy()


def probe_split(model, ae, train, test, kind):
    """kind is 'jepa_pred', 'jepa_ctx', 'ae', or 'raw'."""
    if kind == "raw":
        x_train, x_test = train["context"], test["context"]
        acted = True
    elif kind == "ae":
        x_train, x_test = _embed(ae.encoder, train["context"]), _embed(ae.encoder, test["context"])
        acted = True
    elif kind == "jepa_ctx":
        x_train, x_test = _embed(model.context, train["context"]), _embed(model.context, test["context"])
        acted = True
    else:
        with torch.no_grad():
            z_train = model.context(torch.tensor(train["context"]))
            z_test = model.context(torch.tensor(test["context"]))
            x_train = model.predictor(z_train, torch.tensor(train["action"])).numpy()
            x_test = model.predictor(z_test, torch.tensor(test["action"])).numpy()
        acted = False
    return x_train, x_test, acted


def evaluate_probe(model, ae, train, test):
    out = {"fill_base_rate": float(test["fill"].mean())}
    for target, key, metric in (
        ("fill", "fill", "auc"),
        ("ahead", "ahead", "r2"),
        ("dmid", "dmid", "r2"),
    ):
        out[target] = {}
        for kind in ("raw", "ae", "jepa_ctx", "jepa_pred"):
            x_train, x_test, acted = probe_split(model, ae, train, test, kind)
            actions = (train["action"], test["action"]) if acted else (None, None)
            design_train = _design(x_train, actions[0])
            design_test = _design(x_test, actions[1])
            y_train, y_test = train[key], test[key]
            if metric == "auc":
                weights = fit_logistic(design_train, y_train)
                score = design_test @ weights
                out[target][kind] = auc_score(y_test, score)
            else:
                weights = fit_ridge(design_train, y_train)
                out[target][kind] = r2_score(y_test, design_test @ weights)
            if kind == "jepa_pred" and target == "reward":
                pass
        if target == "fill":
            pass
    # Reward probe on the predicted latent, used by the planner.
    z_train = model.context(torch.tensor(train["context"]))
    pred = model.predictor(z_train, torch.tensor(train["action"])).detach().numpy()
    out["reward_probe"] = fit_ridge(_design(pred), train["reward"])
    with torch.no_grad():
        z_test = model.context(torch.tensor(test["context"])).numpy()
    out["latent"] = latent_stats(z_test)
    return out


def scale_kernel(kernel, alpha_scale=1.0, market_scale=1.0):
    alpha = np.array(kernel.alpha, copy=True) * alpha_scale
    mu = np.array(kernel.mu, copy=True)
    mu[4] *= market_scale
    mu[5] *= market_scale
    rho = branching_ratio(alpha, kernel.beta)
    if rho >= 0.98:
        alpha *= 0.97 / max(rho, 1e-8)
    return ExpHawkes(mu, alpha, kernel.beta)


def acf(values, lags=15):
    x = np.asarray(values, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size < lags + 2:
        return [None] * lags
    x = x - x.mean()
    denom = float(np.dot(x, x))
    if denom <= 0:
        return [None] * lags
    return [float(np.dot(x[:-k], x[k:]) / denom) for k in range(1, lags + 1)]


def bin_series(times, horizon, width=1.0):
    n = max(int(np.floor(horizon / width)), 1)
    counts = np.zeros(n, dtype=np.float64)
    if len(times) == 0:
        return counts
    idx = np.clip(np.floor(np.asarray(times) / width).astype(int), 0, n - 1)
    return np.bincount(idx, minlength=n)[:n].astype(np.float64)


def simulate_path(kernel, marks, seed, horizon, state_dependent=False, gate_params=None):
    rng = np.random.default_rng(seed)
    book = Book.sim()
    flow = Flow(book, kernel.clone(), marks, rng, state_dependent=state_dependent, gate_params=gate_params)
    times, spreads, mids = [], [], []
    while flow.t < horizon and flow.events < 250000:
        flow.next_event()
        _bid, _ask, spread, mid = book.touch()
        times.append(flow.t)
        spreads.append(np.nan if spread is None else spread)
        mids.append(np.nan if mid is None else mid)
    return {
        "time": np.asarray(times),
        "spread": np.asarray(spreads, dtype=np.float64),
        "mid": np.asarray(mids, dtype=np.float64),
        "events": flow.events,
        "replenish": flow.replenish,
        "spread_repairs": flow.spread_repairs,
        "rejected_cancels": flow.rejected_cancels,
        "out_of_range": flow.out_of_range,
        "capacity_rejects": book.capacity_rejects(),
    }


def signature(times, mids, horizon, taus):
    out = []
    for tau in taus:
        grid = np.arange(0.0, horizon, tau)
        if times.size == 0:
            out.append(None)
            continue
        idx = np.searchsorted(times, grid, side="right") - 1
        idx = np.clip(idx, 0, times.size - 1)
        sampled = mids[idx]
        returns = np.diff(sampled)
        out.append(float(np.sum(returns ** 2)))
    return out


def pack_method(rows):
    return {
        "wealth": mean_ci(column(rows, "wealth")),
        "return": mean_ci(column(rows, "return")),
        "sharpe": mean_ci([v for v in column(rows, "sharpe") if v is not None]),
        "filled": mean_ci(column(rows, "filled")),
        "fill_rate": mean_ci(column(rows, "fill_rate")),
        "mean_abs_inv": mean_ci(column(rows, "mean_abs_inv")),
        "end_inv": mean_ci(column(rows, "end_inv")),
        "per_seed": rows,
    }


def compare(left, right, rng):
    return paired_test(left, right, rng)


def run_policy_block(kernel, marks, agents, seeds, reps, env_kw=None):
    env_kw = env_kw or {}
    out = {}
    for name, agent in agents.items():
        print(f"  eval {name}", flush=True)
        out[name] = pack_method(score_agent(agent, kernel, marks, seeds, reps, **env_kw))
    return out


def far_quote_check(kernel, marks):
    env = MarketMakingEnv(kernel, marks, seed=7, episode_steps=20)
    info = env.force_episode(1000, 1000)
    join = MarketMakingEnv(kernel, marks, seed=7, episode_steps=20)
    join_info = join.force_episode(0, 0)
    return {
        "far_reward": info["reward"],
        "far_filled": info["filled"],
        "far_wealth": info["wealth"],
        "join_filled": join_info["filled"],
        "join_reward": join_info["reward"],
    }
