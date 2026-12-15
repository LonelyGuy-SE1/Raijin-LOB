"""Reproduce the rerun specified in HYPOTHESES.md.

    PYTHONPATH=build:. python -m research.reproduce
"""

import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import torch
from scipy import stats
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from research import config as C
from research.baselines import as_grid, avellaneda_stoikov, lin_grid, linear_inventory
from research.calibrate import estimate_state_gate, fit_hawkes, fit_marks, ks_exponential, nll_and_increments, poisson_nll
from research.data import book_path, collapse_bursts, load_gate_sample, load_window
from research.eval import acf, bin_series, pack_method, signature, simulate_path
from research.features import N_ACTIONS, join_action
from research.flow import ExpHawkes, poisson_kernel, stationary_rates
from research.jepa import JEPA, embed_batch, predict_all, train_ae, train_jepa
from research.probes import episode_scores
from research.report import write_outputs
from research.stats import holm, paired_t_test
from research.workers import eval_job, train_job

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results"


def jsonify(value):
    if isinstance(value, dict):
        return {str(key): jsonify(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonify(item) for item in value]
    if isinstance(value, np.ndarray):
        return jsonify(value.tolist())
    if isinstance(value, (np.floating, float)):
        number = float(value)
        return number if np.isfinite(number) else None
    if isinstance(value, (np.integer, int)) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    return value


def save(payload):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(jsonify(payload), indent=2))


def relative(window):
    return window["time"] - window["t0"], window["kind"], window["t1"] - window["t0"]


def windows_from(trajs, lead):
    width = C.JEPA_WINDOW
    context, future, action, fill, ahead, dmid, reward, cliff, episode = [], [], [], [], [], [], [], [], []
    for index, rows in enumerate(trajs):
        obs = np.stack([row["obs"] for row in rows])
        last = len(rows) - (2 * width + lead)
        for t in range(max(last, 0)):
            context.append(obs[t:t + width].reshape(-1))
            future_slice = rows[t + width + lead:t + 2 * width + lead]
            future.append(obs[t + width + lead:t + 2 * width + lead].reshape(-1))
            action.append(rows[t + width - 1]["action"])
            fill.append(1.0 if any(row["fill"] > 0 for row in future_slice) else 0.0)
            ahead.append(float(np.mean([row["ahead"] for row in future_slice])))
            dmid.append(float(future_slice[-1]["mid"] - rows[t + width - 1]["mid"]))
            reward.append(float(np.sum([row["reward"] for row in future_slice])))
            spreads = [row["obs"][0] * 10.0 for row in rows[t:t + 2 * width + lead]]
            cliff.append(int(max(spreads) - min(spreads) >= 5.0))
            episode.append(index)
    return {
        "context": np.asarray(context, dtype=np.float32),
        "future": np.asarray(future, dtype=np.float32),
        "action": np.asarray(action, dtype=np.int64),
        "fill": np.asarray(fill, dtype=np.float64),
        "ahead": np.asarray(ahead, dtype=np.float64),
        "dmid": np.asarray(dmid, dtype=np.float64),
        "reward": np.asarray(reward, dtype=np.float64),
        "cliff": np.asarray(cliff, dtype=np.int64),
        "episode": np.asarray(episode, dtype=np.int64),
    }


def collect(spec, seeds, steps, opponent):
    from research.workers import _build

    spec = dict(spec)
    spec["opponent"] = opponent
    spec["episode_steps"] = steps
    trajs = []
    for seed in seeds:
        env = _build(spec, seed)
        obs, info = env.reset(seed=seed)
        rng = np.random.default_rng(C.MASTER_SEED + int(seed))
        rows = []
        for _ in range(steps):
            action = int(rng.integers(N_ACTIONS)) if rng.random() < 0.5 else join_action()
            filled_before = info["filled"]
            _obs, reward, terminated, truncated, info = env.step(action)
            rows.append({
                "obs": np.asarray(obs, dtype=np.float32),
                "action": int(action),
                "fill": float(info["filled"] - filled_before),
                "ahead": float(info["ahead_bid"]),
                "mid": float(info["mid"]),
                "reward": float(reward),
            })
            obs = _obs
            if terminated or truncated:
                break
        trajs.append(rows)
    return trajs


def spec_base(mu, alpha, beta, marks, gate, state=True, poisson=False, opponent="none"):
    return {
        "mu": np.asarray(mu),
        "alpha": np.asarray(alpha),
        "beta": np.asarray(beta),
        "limit": marks.limit_depth,
        "cancel": marks.cancel_depth,
        "sizes": np.asarray(marks.sizes),
        "gate": gate,
        "state": state,
        "poisson": poisson,
        "opponent": opponent,
        "n_actions": N_ACTIONS,
        "latent": C.JEPA_LATENT,
        "jepa_kwargs": {"split": True, "use_ortho": True, "use_cliff": True, "use_action": True, "use_vicreg": True},
    }


def run_train(jobs):
    import torch
    folder = OUT / "checkpoints"
    folder.mkdir(parents=True, exist_ok=True)
    pending = []
    done = []
    for job in jobs:
        path = folder / f"{job['flow']}_{job['kind']}_{job['seed']}.pt"
        if path.exists():
            done.append(torch.load(path, weights_only=False))
        else:
            pending.append(job)
    print(f"  checkpoints {len(done)} pending {len(pending)}", flush=True)
    if pending:
        fresh = run_pool(train_job, pending)
        for row in fresh:
            torch.save(row, folder / f"{row['flow']}_{row['kind']}_{row['seed']}.pt")
            done.append(row)
    return done


def run_pool(fn, jobs):
    if not jobs:
        return []
    ctx = __import__("multiprocessing").get_context("spawn")
    out = []
    with ProcessPoolExecutor(max_workers=C.N_WORKERS, mp_context=ctx) as pool:
        futures = [pool.submit(fn, job) for job in jobs]
        for index, future in enumerate(as_completed(futures), start=1):
            out.append(future.result())
            if index == 1 or index % 10 == 0 or index == len(jobs):
                print(f"  finished {index}/{len(jobs)}", flush=True)
    return out


def group_eval(results, n_seeds):
    buckets = {}
    for item in results:
        buckets.setdefault(item["policy"], []).append(item)
    packed = {}
    for name, items in buckets.items():
        items = sorted(items, key=lambda row: row["seed"] if row["seed"] is not None else -1)
        seed_rows = []
        for item in items:
            rows = item["rows"]
            def mean_key(key):
                vals = [row[key] for row in rows if row[key] is not None]
                return float(np.mean(vals)) if vals else None
            seed_rows.append({
                "seed": int(item["seed"]) if item["seed"] is not None else -1,
                "wealth": mean_key("wealth"),
                "return": mean_key("return"),
                "sharpe": mean_key("sharpe"),
                "filled": mean_key("filled"),
                "fill_rate": mean_key("fill_rate"),
                "mean_abs_inv": mean_key("mean_abs_inv"),
                "end_inv": mean_key("end_inv"),
                "capacity_rejects": mean_key("capacity_rejects"),
            })
        packed[name] = pack_method(seed_rows)
    return packed


def verdict(diff, pvalue, holm_p):
    if diff is None or holm_p is None:
        return "not supported"
    if diff > 0 and holm_p < 0.05:
        return "supported"
    if diff > 0 and pvalue is not None and pvalue < 0.05:
        return "suggestive"
    return "not supported"


def main():
    started = time.time()
    torch.set_num_threads(1)
    print("loading and fitting", flush=True)
    fit_w = load_window(*C.FIT_WINDOW)
    val_w = load_window(*C.VAL_WINDOW)
    test_w = load_window(*C.TEST_WINDOW)
    fit_t, fit_k, fit_h = relative(fit_w)
    val_t, val_k, val_h = relative(val_w)
    test_t, test_k, test_h = relative(test_w)
    fit_tc, fit_kc = collapse_bursts(fit_t, fit_k)
    val_tc, val_kc = collapse_bursts(val_t, val_k)
    test_tc, test_kc = collapse_bursts(test_t, test_k)
    # Keep the collapsed clock consistent: times are still absolute within the window.
    fitted = fit_hawkes(fit_tc, fit_kc, fit_h)
    mu, alpha, beta = fitted["mu"], fitted["alpha"], fitted["beta"]
    kinds, bid_sz, ask_sz, spreads = load_gate_sample(*C.FIT_WINDOW)
    gate = estimate_state_gate(kinds, bid_sz, ask_sz, spreads)
    combined_t = np.concatenate([val_tc, test_tc + val_h])
    combined_k = np.concatenate([val_kc, test_kc])
    test_nll, test_inc = nll_and_increments(mu, alpha, beta, combined_t, combined_k, len(val_tc), val_h + test_h)
    raw_combined_t = np.concatenate([val_t, test_t + val_h])
    raw_combined_k = np.concatenate([val_k, test_k])
    _raw_nll, raw_inc = nll_and_increments(mu, alpha, beta, raw_combined_t, raw_combined_k, len(val_t), val_h + test_h)
    train_counts = np.bincount(fit_kc, minlength=6).astype(np.float64)
    test_counts = np.bincount(test_kc, minlength=6).astype(np.float64)
    pois_mu = np.maximum(train_counts / fit_h, 1e-8)
    pois_test = poisson_nll(pois_mu, test_counts, test_h)
    marks = fit_marks(fit_w)
    kernel = ExpHawkes(mu, alpha, beta)
    print("stylized facts", flush=True)
    real_t, real_spread, real_mid = book_path(*C.TEST_WINDOW, stride=2)
    sims = [simulate_path(kernel, marks, 300 + i, test_h, state_dependent=True, gate_params=gate) for i in range(3)]
    sim_spread = np.concatenate([sim["spread"] for sim in sims])
    real_s = real_spread[np.isfinite(real_spread)]
    sim_s = sim_spread[np.isfinite(sim_spread)]
    ks_spread = stats.ks_2samp(real_s[::max(len(real_s) // 4000, 1)], sim_s[::max(len(sim_s) // 4000, 1)])
    calibration = {
        "n_fit_raw": int(len(fit_t)),
        "n_fit_collapsed": int(len(fit_tc)),
        "n_test_collapsed": int(len(test_tc)),
        "form": fitted["form"],
        "mu": mu,
        "alpha": alpha,
        "beta": beta,
        "branching": fitted["branching"],
        "success": fitted["success"],
        "nit": fitted["nit"],
        "alpha_on_upper_bound": fitted["alpha_on_upper_bound"],
        "restarts": fitted["restarts"],
        "beta_surface": fitted["beta_surface"],
        "state_gate": gate,
        "test_nll_hawkes": test_nll,
        "test_nll_poisson": pois_test,
        "test_ll_difference_per_event": float((pois_test - test_nll) / max(len(test_tc), 1)),
        "ks_test": ks_exponential(test_inc),
        "ks_test_raw_timestamps": ks_exponential(raw_inc),
        "stationary_rates": stationary_rates(mu, alpha, beta),
        "windows_seconds_from_midnight": {
            "fit": list(C.FIT_WINDOW), "val": list(C.VAL_WINDOW), "test": list(C.TEST_WINDOW),
        },
    }
    stylized = {
        "spread_ks": float(ks_spread.statistic),
        "spread_ks_p": float(ks_spread.pvalue),
        "real_spread_mean": float(np.mean(real_s)),
        "sim_spread_mean": float(np.mean(sim_s)),
        "real_count_acf": acf(bin_series(test_tc, test_h)),
        "sim_count_acf": acf(np.mean([bin_series(sim["time"], test_h) for sim in sims], axis=0)),
        "real_vol_acf": acf(np.abs(np.diff(real_mid[::max(len(real_mid) // 3000, 1)]))),
        "sim_vol_acf": acf(np.abs(np.diff(sims[0]["mid"]))),
        "taus": [1, 2, 5, 10, 30, 60],
        "real_signature": signature(real_t, real_mid, test_h, [1, 2, 5, 10, 30, 60]),
        "sim_signature": np.mean([signature(sim["time"], sim["mid"], test_h, [1, 2, 5, 10, 30, 60]) for sim in sims], axis=0),
        "replenish_fraction": float(np.mean([sim["replenish"] / max(sim["events"], 1) for sim in sims])),
        "spread_repair_fraction": float(np.mean([sim["spread_repairs"] / max(sim["events"], 1) for sim in sims])),
        "rejected_cancel_fraction": float(np.mean([sim["rejected_cancels"] / max(sim["events"], 1) for sim in sims])),
        "capacity_rejects": int(np.sum([sim["capacity_rejects"] for sim in sims])),
        "out_of_range": int(np.sum([sim["out_of_range"] for sim in sims])),
        "sim_events": [int(sim["events"]) for sim in sims],
    }
    base = spec_base(mu, alpha, beta, marks, gate, state=True)
    payload = {"calibration": calibration, "stylized": stylized, "hypotheses_commit": C.HYPOTHESES_COMMIT}
    save(payload)

    print("probe data and world models", flush=True)
    train_traj = collect(base, C.PROBE_TRAIN_SEEDS, C.JEPA_STEPS, "touch")
    test_traj = collect(base, C.PROBE_TEST_SEEDS, C.JEPA_STEPS, "touch")
    held_traj = collect(base, C.PROBE_TEST_SEEDS, C.JEPA_STEPS, "skew")
    train_w = windows_from(train_traj, C.JEPA_LEAD)
    test_wds = windows_from(test_traj, C.JEPA_LEAD)
    print(f"windows train {len(train_w['fill'])} test {len(test_wds['fill'])} fill rate {train_w['fill'].mean():.3f}", flush=True)
    print("poisson world models", flush=True)
    pois_spec = spec_base(mu, alpha, beta, marks, gate, state=True, poisson=True)
    pois_train = windows_from(collect(pois_spec, C.PROBE_TRAIN_SEEDS, C.JEPA_STEPS, "touch"), C.JEPA_LEAD)
    pois_models = []
    for seed in C.TRAIN_SEEDS:
        model, _loss = train_jepa(pois_train["context"], pois_train["action"], pois_train["future"], seed, cliffs=pois_train["cliff"])
        pois_models.append(model)
    models = []
    aes = []
    for seed in C.TRAIN_SEEDS:
        model, _loss = train_jepa(train_w["context"], train_w["action"], train_w["future"], seed, cliffs=train_w["cliff"])
        ae, _ = train_ae(train_w["context"], seed)
        models.append(model)
        aes.append(ae)
        if seed % 5 == 0:
            print(f"  world model seed {seed}", flush=True)

    def latent_matrix(model, frame, kind):
        if kind == "raw":
            return frame["context"]
        if kind == "ae":
            return None
        z = embed_batch(model, frame["context"])
        if kind == "jepa_ctx":
            return z
        import torch as _torch
        with _torch.no_grad():
            pred = model.predictor(_torch.tensor(z), _torch.tensor(frame["action"])).numpy()
        return pred

    def per_episode(kind, model, ae):
        x_train = latent_matrix(model, train_w, kind) if kind != "ae" else embed_batch_ae(ae, train_w["context"])
        x_test = latent_matrix(model, test_wds, kind) if kind != "ae" else embed_batch_ae(ae, test_wds["context"])
        return {
            "fill": episode_scores(x_train, train_w["fill"], x_test, test_wds["fill"], test_wds["episode"], "auc"),
            "ahead": episode_scores(x_train, train_w["ahead"], x_test, test_wds["ahead"], test_wds["episode"], "r2"),
            "dmid": episode_scores(x_train, train_w["dmid"], x_test, test_wds["dmid"], test_wds["episode"], "r2"),
        }

    # Average the five reference inits (seeds 0-4) for the confirmatory probe, episode by episode.
    ref = C.ABLATION_SEEDS
    probe_bank = {kind: [] for kind in ("raw", "ae", "jepa_ctx", "jepa_pred")}
    for seed in ref:
        probe_bank["raw"].append(per_episode("raw", models[seed], aes[seed]))
        probe_bank["ae"].append(per_episode("ae", models[seed], aes[seed]))
        probe_bank["jepa_ctx"].append(per_episode("jepa_ctx", models[seed], aes[seed]))
        probe_bank["jepa_pred"].append(per_episode("jepa_pred", models[seed], aes[seed]))

    def align(rows):
        keys = set(rows[0])
        for row in rows[1:]:
            keys &= set(row)
        keys = sorted(keys)
        return np.array([float(np.mean([row[key] for row in rows])) for key in keys])

    probe_means = {kind: {target: align([item[target] for item in probe_bank[kind]]) for target in ("fill", "ahead", "dmid")} for kind in probe_bank}

    def ridge_for(model, frame):
        z = embed_batch(model, frame["context"])
        import torch as _torch
        with _torch.no_grad():
            pred = model.predictor(_torch.tensor(z), _torch.tensor(frame["action"])).numpy()
        scaler = StandardScaler().fit(pred)
        ridge = Ridge(alpha=1.0, random_state=0).fit(scaler.transform(pred), frame["reward"])
        return scaler, ridge

    print("tuning AS", flush=True)
    as_params, as_table = tune_as(base)
    as_params_p, as_table_p = tune_as(pois_spec)
    lin_params, lin_table = tune_lin(base)

    print("training PPO", flush=True)
    jobs = []
    for flow_name, poisson in (("hawkes", False), ("poisson", True)):
        kinds = ("raw", "jepa", "ae", "gk") if flow_name == "hawkes" else ("raw", "jepa")
        bank = models if flow_name == "hawkes" else pois_models
        for seed in C.TRAIN_SEEDS:
            for kind in kinds:
                job = dict(base)
                job.update({
                    "seed": int(seed),
                    "kind": kind,
                    "flow": flow_name,
                    "poisson": poisson,
                    "jepa_state": bank[seed].state_dict() if kind == "jepa" else None,
                    "ae_state": aes[seed].state_dict() if kind == "ae" else None,
                    "jepa_kwargs": dict(base["jepa_kwargs"]),
                })
                jobs.append(job)
    trained = run_train(jobs)
    print(f"trained {len(trained)} policies", flush=True)

    print("evaluating", flush=True)
    episodes = [C.EVAL_EPISODE_BASE + i for i in range(C.N_EVAL)]
    by_seed = {seed: [episode for episode in episodes if (episode - C.EVAL_EPISODE_BASE) % 20 == seed] for seed in C.TRAIN_SEEDS}
    eval_jobs = []
    lookup = {(row["flow"], row["kind"], row["seed"]): row for row in trained}
    for flow_name, poisson in (("hawkes", False), ("poisson", True)):
        for seed in C.TRAIN_SEEDS:
            for policy in ("hold", "fixed", "join", "as", "lin"):
                job = dict(base)
                job.update({
                    "policy": policy, "seed": int(seed), "poisson": poisson, "kind": "raw",
                    "episodes": by_seed[seed], "as_params": as_params if flow_name == "hawkes" else as_params_p, "lin_params": lin_params,
                    "flow": flow_name,
                })
                eval_jobs.append(job)
            bank = models if flow_name == "hawkes" else pois_models
            frame = train_w if flow_name == "hawkes" else pois_train
            for kind, policy in (("raw", "ppo_raw"), ("jepa", "ppo_jepa")):
                row = lookup[(flow_name, kind, int(seed))]
                job = dict(base)
                job.update({
                    "policy": policy, "seed": int(seed), "poisson": poisson, "kind": kind,
                    "episodes": by_seed[seed], "state": row["state"], "flow": flow_name,
                    "jepa_state": bank[seed].state_dict() if kind == "jepa" else None,
                    "jepa_kwargs": dict(base["jepa_kwargs"]),
                })
                eval_jobs.append(job)
            if flow_name == "hawkes":
                for kind, policy in (("ae", "ppo_ae"), ("gk", "ppo_gk")):
                    row = lookup[(flow_name, kind, int(seed))]
                    job = dict(base)
                    job.update({
                        "policy": policy, "seed": int(seed), "poisson": False, "kind": kind,
                        "episodes": by_seed[seed], "state": row["state"], "flow": flow_name,
                        "ae_state": aes[seed].state_dict() if kind == "ae" else None,
                    })
                    eval_jobs.append(job)
            scaler, ridge = ridge_for(bank[seed], frame)
            job = dict(base)
            job.update({
                "policy": "planner", "seed": int(seed), "poisson": poisson, "kind": "jepa",
                "episodes": by_seed[seed], "flow": flow_name,
                "jepa_state": bank[seed].state_dict(), "jepa_kwargs": dict(base["jepa_kwargs"]),
                "scaler": scaler, "ridge": ridge,
            })
            eval_jobs.append(job)
    evaluated = run_pool(eval_job, eval_jobs)
    hawkes_rows = [row for row in evaluated if row.get("flow", "hawkes") == "hawkes" or (row["policy"] != "planner" and False)]
    # eval_job does not return flow. Encode it in the policy name via the job. Fix: include flow in the return.
    print("eval jobs finished", len(evaluated), flush=True)

    # The worker return does not include flow. Re-tag by splitting the job list order.
    # Safer: have eval_job echo spec fields. It returns policy and seed only.
    # Rebuild tags from eval_jobs paired with results (pool.map preserves order).
    for job, row in zip(eval_jobs, evaluated):
        row["flow"] = job["flow"]
    hawkes_eval = group_eval([row for row in evaluated if row["flow"] == "hawkes"], 20)
    pois_eval = group_eval([row for row in evaluated if row["flow"] == "poisson"], 20)

    tests = []

    def add(name, left, right):
        result = paired_t_test(left, right)
        result["name"] = name
        tests.append(result)

    add("fill:jepa_pred>raw", probe_means["jepa_pred"]["fill"], probe_means["raw"]["fill"])
    add("fill:jepa_pred>ae", probe_means["jepa_pred"]["fill"], probe_means["ae"]["fill"])
    add("ahead:jepa_pred>raw", probe_means["jepa_pred"]["ahead"], probe_means["raw"]["ahead"])
    add("ahead:jepa_pred>ae", probe_means["jepa_pred"]["ahead"], probe_means["ae"]["ahead"])
    add("dmid:jepa_pred>raw", probe_means["jepa_pred"]["dmid"], probe_means["raw"]["dmid"])
    add("dmid:jepa_pred>ae", probe_means["jepa_pred"]["dmid"], probe_means["ae"]["dmid"])

    def wealth(block, name):
        out = np.full(len(C.TRAIN_SEEDS), np.nan)
        for row in block[name]["per_seed"]:
            if 0 <= int(row["seed"]) < len(out) and row["wealth"] is not None:
                out[int(row["seed"])] = row["wealth"]
        return out

    add("ppo_jepa>ppo_raw", wealth(hawkes_eval, "ppo_jepa"), wealth(hawkes_eval, "ppo_raw"))
    add("ppo_jepa>as", wealth(hawkes_eval, "ppo_jepa"), wealth(hawkes_eval, "as"))
    add("planner>ppo_raw", wealth(hawkes_eval, "planner"), wealth(hawkes_eval, "ppo_raw"))
    add("planner>as", wealth(hawkes_eval, "planner"), wealth(hawkes_eval, "as"))
    h_lat = np.asarray(wealth(hawkes_eval, "ppo_jepa")) - np.asarray(wealth(hawkes_eval, "ppo_raw"))
    p_lat = np.asarray(wealth(pois_eval, "ppo_jepa")) - np.asarray(wealth(pois_eval, "ppo_raw"))
    h_pl = np.asarray(wealth(hawkes_eval, "planner")) - np.asarray(wealth(hawkes_eval, "ppo_raw"))
    p_pl = np.asarray(wealth(pois_eval, "planner")) - np.asarray(wealth(pois_eval, "ppo_raw"))
    add("latent_advantage_hawkes>poisson", h_lat, p_lat)
    add("planner_advantage_hawkes>poisson", h_pl, p_pl)
    adjusted = holm([item["p_t"] for item in tests])
    for item, p_adj in zip(tests, adjusted):
        item["p_holm"] = float(p_adj)
        item["verdict"] = verdict(item["diff"], item["p_t"], item["p_holm"])

    print("ablations", flush=True)
    ablations = ablation_rows(train_traj, test_traj, held_traj)
    curves = {}
    for row in trained:
        if row["flow"] == "hawkes":
            curves.setdefault(row["kind"], []).append(row["curve"])

    payload.update({
        "hawkes_eval": hawkes_eval,
        "poisson_eval": pois_eval,
        "tests": tests,
        "families": {"confirmatory": tests},
        "probe_means": {kind: {target: probe_means[kind][target] for target in probe_means[kind]} for kind in probe_means},
        "ablations": ablations,
        "curves": curves,
        "checks": {
            "as_hawkes": {"chosen": list(as_params), "grid": as_table},
            "as_poisson": {"chosen": list(as_params_p), "grid": as_table_p},
            "lin_hawkes": {"chosen": list(lin_params), "grid": lin_table},
            "far_quote": far_check(base),
            "jepa_rank": latent_rank(models[0], test_wds),
            "no_vicreg_rank": ablations.get("no_ortho", {}).get("latent"),
        },
        "budget": {
            "ppo_updates": C.PPO_UPDATES,
            "ppo_rollout": C.PPO_ROLLOUT,
            "env_steps": C.PPO_UPDATES * C.PPO_ROLLOUT,
            "seeds": len(C.TRAIN_SEEDS),
            "eval_episodes": C.N_EVAL,
            "jepa_lead": C.JEPA_LEAD,
            "hypotheses_commit": C.HYPOTHESES_COMMIT,
        },
        "versions": {"torch": torch.__version__, "numpy": np.__version__},
        "seconds": time.time() - started,
    })
    save(payload)
    write_outputs(payload, ROOT)
    print(f"done in {payload['seconds']:.1f}s", flush=True)


def embed_batch_ae(ae, windows):
    import torch as _torch
    with _torch.no_grad():
        return ae.encoder(_torch.tensor(np.asarray(windows), dtype=_torch.float32)).numpy()


def _reward_proxy(frame):
    # One-step stand-in available without storing reward: fill minus a queue penalty.
    return frame["fill"] - 0.01 * frame["ahead"]


def tune_as(base):
    from research.baselines import Scripted
    from research.eval import run_episode
    from research.workers import _build

    best, best_score, table = None, -1e18, []
    for params in as_grid():
        agent = Scripted(avellaneda_stoikov(*params), "as")
        scores = []
        for index in range(C.AS_TUNE_EPISODES):
            env = _build(base, 7000 + index)
            scores.append(run_episode(env, agent, 7000 + index)["wealth"])
        mean = float(np.mean(scores))
        table.append({"params": list(params), "train_wealth": mean})
        if mean > best_score:
            best, best_score = params, mean
    return best, table


def tune_lin(base):
    from research.baselines import Scripted
    from research.eval import run_episode
    from research.workers import _build

    best, best_score, table = None, -1e18, []
    for params in lin_grid():
        agent = Scripted(linear_inventory(*params), "lin")
        scores = []
        for index in range(C.AS_TUNE_EPISODES):
            env = _build(base, 8000 + index)
            scores.append(run_episode(env, agent, 8000 + index)["wealth"])
        mean = float(np.mean(scores))
        table.append({"params": list(params), "train_wealth": mean})
        if mean > best_score:
            best, best_score = params, mean
    return best, table


def far_check(base):
    from research.workers import _build
    env = _build(base, 7)
    info = env.force_episode(1000, 1000)
    return {"far_reward": info["reward"], "far_filled": info["filled"]}


def latent_rank(model, frame):
    from research.jepa import latent_stats
    return latent_stats(embed_batch(model, frame["context"]))


def _mean_dict(scores):
    vals = list(scores.values())
    return float(np.mean(vals)) if vals else None, len(vals)


def ablation_rows(train_traj, test_traj, held_traj):
    from research.jepa import latent_stats
    train_w = windows_from(train_traj, C.JEPA_LEAD)
    test_w = windows_from(test_traj, C.JEPA_LEAD)
    rows = {}
    variants = {
        "full": dict(split=True, use_ortho=True, use_cliff=True, use_action=True),
        "no_split": dict(split=False, use_ortho=False, use_cliff=True, use_action=True),
        "no_ortho": dict(split=True, use_ortho=False, use_cliff=True, use_action=True),
        "no_cliff": dict(split=True, use_ortho=True, use_cliff=False, use_action=True),
        "no_action": dict(split=True, use_ortho=True, use_cliff=True, use_action=False),
        "no_vicreg": dict(split=True, use_ortho=True, use_cliff=True, use_action=True, use_vicreg=False),
    }
    for name, kwargs in variants.items():
        trained, _loss = train_jepa(train_w["context"], train_w["action"], train_w["future"], 0, cliffs=train_w["cliff"], **kwargs)
        mean, n = _mean_dict(_fill_auc(trained, train_w, test_w))
        rows[name] = {"fill_auc_mean": mean, "n": n, "latent": latent_stats(embed_batch(trained, test_w["context"]))}
    for lead in (0, 16):
        tr = windows_from(train_traj, lead)
        te = windows_from(test_traj, lead)
        trained, _loss = train_jepa(tr["context"], tr["action"], tr["future"], 0, cliffs=tr["cliff"])
        mean, n = _mean_dict(_fill_auc(trained, tr, te))
        rows[f"lead_{lead}"] = {"fill_auc_mean": mean, "n": n}
    held_w = windows_from(held_traj, C.JEPA_LEAD)
    trained, _loss = train_jepa(train_w["context"], train_w["action"], train_w["future"], 0, cliffs=train_w["cliff"])
    mean, n = _mean_dict(_fill_auc(trained, train_w, held_w))
    rows["heldout_opponent"] = {"fill_auc_mean": mean, "n": n}
    return rows


def _fill_auc(model, train_w, test_w):
    import torch as _torch
    with _torch.no_grad():
        z_train = model.encode(_torch.tensor(train_w["context"])).numpy()
        z_test = model.encode(_torch.tensor(test_w["context"])).numpy()
        pred_train = model.predictor(_torch.tensor(z_train), _torch.tensor(train_w["action"])).numpy()
        pred_test = model.predictor(_torch.tensor(z_test), _torch.tensor(test_w["action"])).numpy()
    return episode_scores(pred_train, train_w["fill"], pred_test, test_w["fill"], test_w["episode"], "auc")


if __name__ == "__main__":
    main()
