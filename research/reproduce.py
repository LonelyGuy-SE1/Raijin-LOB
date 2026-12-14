"""Reproduce calibration, probes, policies, and the paper tables.

Run from the repository root, with the pybind module on PYTHONPATH:

    PYTHONPATH=build:. .venv/bin/python -m research.reproduce
"""

import json
import time
from pathlib import Path

import numpy as np
import torch
from scipy import stats

from research import config as C
from research.agents import gk_encode, train_ppo
from research.baselines import (
    Scripted, as_grid, avellaneda_stoikov, fixed_spread, hold, join_touch, lin_grid, linear_inventory,
)
from research.calibrate import fit_hawkes, fit_marks, ks_exponential, nll_and_increments, poisson_nll
from research.data import book_path, load_window, price_span
from research.eval import (
    acf, bin_series, collect, compare, evaluate_probe, far_quote_check, pack_method, scale_kernel,
    score_scripted, score_trained, signature, simulate_path, supervised_arrays, tune,
)
from research.flow import ExpHawkes, branching_ratio, poisson_kernel, stationary_rates
from research.jepa import Planner, latent_encode, train_ae, train_jepa
from research.report import write_outputs
from research.stats import holm, one_sample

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
    times = window["time"] - window["t0"]
    return times, window["kind"], window["t1"] - window["t0"]


def train_learned(kernel, marks, train_rows, test_rows, with_ae, with_gk, label):
    print(f"training learned agents on {label}", flush=True)
    make = lambda seed: __import__("research.env", fromlist=["MarketMakingEnv"]).MarketMakingEnv(kernel, marks, seed=seed)
    raw, jepa_agents, ae_agents, gk_agents, planners, probes, curves = [], [], [], [], [], [], {}
    models = []
    aes = []
    for index, seed in enumerate(C.TRAIN_SEEDS):
        print(f"  seed {seed}", flush=True)
        model, _loss = train_jepa(train_rows["context"], train_rows["action"], train_rows["future"], seed)
        models.append(model)
        ae = None
        if with_ae:
            ae, _ = train_ae(train_rows["context"], seed)
            aes.append(ae)
        probe = evaluate_probe(model, ae if ae is not None else aes[0] if aes else _dummy_ae(train_rows), train_rows, test_rows)
        # AE is required for the probe comparison. Hawkes always passes with_ae.
        probes.append(probe)
        planners.append(Planner(model, probe["reward_probe"]))
        agent, info = train_ppo(make, seed)
        raw.append(agent)
        curves.setdefault("ppo_raw", []).append(info["curve"])
        agent, info = train_ppo(make, seed, encode=latent_encode(model.context), obs_dim=C.JEPA_LATENT)
        jepa_agents.append(agent)
        curves.setdefault("ppo_jepa", []).append(info["curve"])
        if with_ae:
            agent, info = train_ppo(make, seed, encode=latent_encode(ae.encoder), obs_dim=C.JEPA_LATENT)
            ae_agents.append(agent)
            curves.setdefault("ppo_ae", []).append(info["curve"])
        if with_gk:
            agent, info = train_ppo(make, seed, encode=gk_encode, obs_dim=3)
            gk_agents.append(agent)
            curves.setdefault("ppo_gk", []).append(info["curve"])
    return {
        "ppo_raw": raw,
        "ppo_jepa": jepa_agents,
        "ppo_ae": ae_agents,
        "ppo_gk": gk_agents,
        "planner": planners,
        "models": models,
        "aes": aes,
        "probes": probes,
        "curves": curves,
    }


def _dummy_ae(rows):
    model, _ = train_ae(rows["context"], 0)
    return model


def metric_matrix(block, key):
    return [row[key] for row in block["per_seed"]]


def main():
    started = time.time()
    torch.set_num_threads(4)
    print("loading LOBSTER windows", flush=True)
    fit_w = load_window(*C.FIT_WINDOW)
    val_w = load_window(*C.VAL_WINDOW)
    test_w = load_window(*C.TEST_WINDOW)
    fit_t, fit_k, fit_h = relative(fit_w)
    val_t, val_k, val_h = relative(val_w)
    test_t, test_k, test_h = relative(test_w)
    print(f"events fit/val/test {len(fit_t)}/{len(val_t)}/{len(test_t)}", flush=True)

    print("fitting Hawkes", flush=True)
    fitted = fit_hawkes(fit_t, fit_k, fit_h)
    mu, alpha, beta = fitted["mu"], fitted["alpha"], fitted["beta"]
    kernel = ExpHawkes(mu, alpha, beta)
    combined_t = np.concatenate([val_t, test_t + val_h])
    combined_k = np.concatenate([val_k, test_k])
    test_nll, test_inc = nll_and_increments(mu, alpha, beta, combined_t, combined_k, len(val_t), val_h + test_h)
    train_nll, train_inc = nll_and_increments(mu, alpha, beta, fit_t, fit_k, 0, fit_h)
    test_counts = np.bincount(test_k, minlength=6).astype(np.float64)
    train_counts = np.bincount(fit_k, minlength=6).astype(np.float64)
    pois_mu = np.maximum(train_counts / fit_h, 1e-8)
    pois_test = poisson_nll(pois_mu, test_counts, test_h)
    calibration = {
        "source": "LOBSTER AAPL 2012-06-21 level 10, via the public sample mirror",
        "windows_seconds_from_midnight": {
            "fit": list(C.FIT_WINDOW), "val": list(C.VAL_WINDOW), "test": list(C.TEST_WINDOW),
        },
        "n_fit": int(len(fit_t)), "n_val": int(len(val_t)), "n_test": int(len(test_t)),
        "form": fitted["form"],
        "mu": mu, "alpha": alpha, "beta": beta,
        "branching": fitted["branching"],
        "train_nll": train_nll,
        "test_nll_hawkes": test_nll,
        "test_nll_poisson": pois_test,
        "test_ll_difference_per_event": float((pois_test - test_nll) / max(len(test_t), 1)),
        "ks_test": ks_exponential(test_inc),
        "ks_train": ks_exponential(train_inc),
        "qq_increments": np.quantile(test_inc, np.linspace(0.01, 0.99, 80)),
        "qq_exponential": stats.expon.ppf(np.linspace(0.01, 0.99, 80)),
        "type_counts_fit": train_counts,
        "stationary_rates": stationary_rates(mu, alpha, beta),
        "optimizer": {"diag_nll": fitted["diag_nll"], "full_nll": fitted["full_nll"],
                      "success_diag": fitted["success_diag"], "success_full": fitted["success_full"]},
    }
    marks = fit_marks(fit_w)
    print("stylized facts", flush=True)
    real_t, real_spread, real_mid = book_path(*C.TEST_WINDOW, stride=1)
    sims = [simulate_path(kernel, marks, 300 + i, test_h) for i in range(5)]
    sim_spread = np.concatenate([sim["spread"] for sim in sims])
    real_s = real_spread[np.isfinite(real_spread)]
    sim_s = sim_spread[np.isfinite(sim_spread)]
    ks_spread = stats.ks_2samp(real_s[:: max(len(real_s) // 8000, 1)], sim_s[:: max(len(sim_s) // 8000, 1)])
    real_counts = bin_series(test_t, test_h)
    sim_counts = np.mean([bin_series(sim["time"], test_h) for sim in sims], axis=0)
    real_abs = np.abs(np.diff(real_mid[:: max(len(real_mid) // 4000, 1)]))
    sim_abs = np.abs(np.diff(sims[0]["mid"]))
    taus = [1, 2, 5, 10, 30, 60]
    stylized = {
        "spread_ks": float(ks_spread.statistic),
        "spread_ks_p": float(ks_spread.pvalue),
        "real_spread_mean": float(np.mean(real_s)),
        "sim_spread_mean": float(np.mean(sim_s)),
        "real_count_acf": acf(real_counts),
        "sim_count_acf": acf(sim_counts),
        "real_vol_acf": acf(real_abs),
        "sim_vol_acf": acf(sim_abs),
        "taus": taus,
        "real_signature": signature(real_t, real_mid, test_h, taus),
        "sim_signature": np.mean([signature(sim["time"], sim["mid"], test_h, taus) for sim in sims], axis=0),
        "replenish_fraction": float(np.mean([sim["replenish"] / max(sim["events"], 1) for sim in sims])),
        "spread_repair_fraction": float(np.mean([sim["spread_repairs"] / max(sim["events"], 1) for sim in sims])),
        "rejected_cancel_fraction": float(np.mean([sim["rejected_cancels"] / max(sim["events"], 1) for sim in sims])),
        "out_of_range": int(np.sum([sim["out_of_range"] for sim in sims])),
        "capacity_rejects": int(np.sum([sim["capacity_rejects"] for sim in sims])),
        "sim_events": [int(sim["events"]) for sim in sims],
    }
    payload = {"calibration": calibration, "stylized": stylized}
    save(payload)

    print("behavior data and models", flush=True)
    pois = poisson_kernel(kernel)
    hawkes_train = supervised_arrays(collect(kernel, marks, C.TRAIN_SEEDS, C.JEPA_STEPS), C.JEPA_HORIZON)
    hawkes_test = supervised_arrays(collect(kernel, marks, C.PROBE_SEEDS, C.JEPA_STEPS), C.JEPA_HORIZON)
    pois_train = supervised_arrays(collect(pois, marks, C.TRAIN_SEEDS, C.JEPA_STEPS), C.JEPA_HORIZON)
    pois_test = supervised_arrays(collect(pois, marks, C.PROBE_SEEDS, C.JEPA_STEPS), C.JEPA_HORIZON)
    learned_h = train_learned(kernel, marks, hawkes_train, hawkes_test, True, True, "hawkes")
    learned_p = train_learned(pois, marks, pois_train, pois_test, False, False, "poisson")

    print("tuning scripted baselines on train seeds only", flush=True)
    as_h, as_table_h = tune(avellaneda_stoikov, as_grid(), kernel, marks)
    as_p, as_table_p = tune(avellaneda_stoikov, as_grid(), pois, marks)
    lin_h, lin_table_h = tune(linear_inventory, lin_grid(), kernel, marks)
    scripted_h = {
        "hold": Scripted(hold, "hold"),
        "fixed": Scripted(fixed_spread, "fixed"),
        "join": Scripted(join_touch, "join"),
        "as": Scripted(avellaneda_stoikov(*as_h), "as"),
        "lin": Scripted(linear_inventory(*lin_h), "lin"),
    }
    scripted_p = {
        "hold": Scripted(hold, "hold"),
        "fixed": Scripted(fixed_spread, "fixed"),
        "join": Scripted(join_touch, "join"),
        "as": Scripted(avellaneda_stoikov(*as_p), "as"),
        "lin": Scripted(linear_inventory(*lin_h), "lin"),
    }

    def evaluate_flow(kernel_f, learned, scripted, label):
        print(f"evaluating {label}", flush=True)
        block = {}
        for name, agent in scripted.items():
            print(f"  {name}", flush=True)
            block[name] = pack_method(score_scripted(agent, kernel_f, marks, C.N_REPS))
        for name in ("ppo_raw", "ppo_jepa", "planner"):
            if learned[name]:
                print(f"  {name}", flush=True)
                block[name] = pack_method(score_trained(learned[name], kernel_f, marks, C.N_REPS))
        if learned["ppo_ae"]:
            print("  ppo_ae", flush=True)
            block["ppo_ae"] = pack_method(score_trained(learned["ppo_ae"], kernel_f, marks, C.N_REPS))
        if learned["ppo_gk"]:
            print("  ppo_gk", flush=True)
            block["ppo_gk"] = pack_method(score_trained(learned["ppo_gk"], kernel_f, marks, C.N_REPS))
        return block

    hawkes_eval = evaluate_flow(kernel, learned_h, scripted_h, "hawkes")
    pois_eval = evaluate_flow(pois, learned_p, scripted_p, "poisson")

    rng = np.random.default_rng(C.MASTER_SEED)
    families = {"representation": [], "policy": [], "flow": []}

    def add(family, name, result):
        families[family].append({"name": name, **result})

    def probe_values(learned, target, kind):
        return [probe[target][kind] for probe in learned["probes"]]

    for target in ("fill", "ahead", "dmid"):
        raw_point = probe_values(learned_h, target, "raw")[0]
        jepa_vals = probe_values(learned_h, target, "jepa_pred")
        ae_vals = probe_values(learned_h, target, "ae")
        add("representation", f"{target}:jepa_pred>raw", one_sample(jepa_vals, raw_point, rng))
        add("representation", f"{target}:jepa_pred>ae", compare(jepa_vals, ae_vals, rng))

    def wealth(block, name):
        return metric_matrix(block[name], "wealth")

    add("policy", "ppo_jepa>ppo_raw", compare(wealth(hawkes_eval, "ppo_jepa"), wealth(hawkes_eval, "ppo_raw"), rng))
    add("policy", "ppo_jepa>as", compare(wealth(hawkes_eval, "ppo_jepa"), wealth(hawkes_eval, "as"), rng))
    add("policy", "planner>ppo_raw", compare(wealth(hawkes_eval, "planner"), wealth(hawkes_eval, "ppo_raw"), rng))
    add("policy", "planner>as", compare(wealth(hawkes_eval, "planner"), wealth(hawkes_eval, "as"), rng))
    h_lat = np.asarray(wealth(hawkes_eval, "ppo_jepa")) - np.asarray(wealth(hawkes_eval, "ppo_raw"))
    p_lat = np.asarray(wealth(pois_eval, "ppo_jepa")) - np.asarray(wealth(pois_eval, "ppo_raw"))
    h_pl = np.asarray(wealth(hawkes_eval, "planner")) - np.asarray(wealth(hawkes_eval, "ppo_raw"))
    p_pl = np.asarray(wealth(pois_eval, "planner")) - np.asarray(wealth(pois_eval, "ppo_raw"))
    add("flow", "latent_advantage_hawkes>poisson", compare(h_lat, p_lat, rng))
    add("flow", "planner_advantage_hawkes>poisson", compare(h_pl, p_pl, rng))
    for family in families.values():
        pvalues = [item["p_bootstrap"] if item["p_bootstrap"] is not None and np.isfinite(item["p_bootstrap"]) else 1.0 for item in family]
        adjusted = holm(pvalues)
        for item, p_adj in zip(family, adjusted):
            item["p_holm"] = float(p_adj)
            item["sign"] = "positive" if item["diff"] > 0 else "negative"
            item["verdict"] = "supported" if item["diff"] > 0 and item["p_holm"] < 0.05 else (
                "suggestive" if item["diff"] > 0 and item["lo"] > 0 else "not supported"
            )

    payload.update({
        "hawkes_eval": hawkes_eval,
        "poisson_eval": pois_eval,
        "families": families,
        "probes_hawkes": [{
            "fill": item["fill"], "ahead": item["ahead"], "dmid": item["dmid"], "latent": item["latent"],
            "fill_base_rate": item["fill_base_rate"],
        } for item in learned_h["probes"]],
        "probes_poisson": [{
            "fill": item["fill"], "ahead": item["ahead"], "dmid": item["dmid"], "latent": item["latent"],
            "fill_base_rate": item["fill_base_rate"],
        } for item in learned_p["probes"]],
        "curves": learned_h["curves"],
    })
    save(payload)
    print("checkpoint after policy evaluation", flush=True)

    print("representation ablations", flush=True)
    ablations = {}
    for name, kwargs in (
        ("no_ema", {"use_ema": False}),
        ("no_action", {"use_action": False}),
        ("no_vicreg", {"use_vicreg": False}),
        ("latent_8", {"latent": 8}),
        ("latent_32", {"latent": 32}),
    ):
        model, _loss = train_jepa(hawkes_train["context"], hawkes_train["action"], hawkes_train["future"], 0, **kwargs)
        ablations[name] = evaluate_probe(model, learned_h["aes"][0], hawkes_train, hawkes_test)
    horizon_rows = supervised_arrays(collect(kernel, marks, C.TRAIN_SEEDS, C.JEPA_STEPS), 4)
    horizon_test = supervised_arrays(collect(kernel, marks, C.PROBE_SEEDS, C.JEPA_STEPS), 4)
    model_h, _loss = train_jepa(horizon_rows["context"], horizon_rows["action"], horizon_rows["future"], 0)
    ablations["horizon_4"] = evaluate_probe(model_h, learned_h["aes"][0], horizon_rows, horizon_test)

    print("sensitivity", flush=True)
    sensitivity = {}
    scenarios = {
        "fee_0.5": ({}, {"fee": 0.5}),
        "latency_5": ({}, {"latency": 5}),
        "alpha_0.75": ({"alpha_scale": 0.75}, {}),
        "alpha_high": ({"alpha_scale": 0.9 / max(kernel.rho, 1e-6)}, {}),
        "toxic_markets": ({"market_scale": 2.0}, {}),
    }
    base_agents = {
        "ppo_raw": learned_h["ppo_raw"],
        "ppo_jepa": learned_h["ppo_jepa"],
        "as": scripted_h["as"],
    }
    for name, (k_kw, e_kw) in scenarios.items():
        print(f"  {name}", flush=True)
        kern = scale_kernel(kernel, **k_kw) if k_kw else kernel
        sensitivity[name] = {}
        sensitivity[name]["ppo_raw"] = pack_method(score_trained(base_agents["ppo_raw"], kern, marks, 1, **e_kw))
        sensitivity[name]["ppo_jepa"] = pack_method(score_trained(base_agents["ppo_jepa"], kern, marks, 1, **e_kw))
        sensitivity[name]["as"] = pack_method(score_scripted(base_agents["as"], kern, marks, 1, **e_kw))
    print("  poisson transfer", flush=True)
    sensitivity["poisson_transfer"] = {
        "ppo_raw": pack_method(score_trained(learned_h["ppo_raw"], pois, marks, 1)),
        "ppo_jepa": pack_method(score_trained(learned_h["ppo_jepa"], pois, marks, 1)),
        "as": pack_method(score_scripted(scripted_h["as"], pois, marks, 1)),
    }

    print("replay", flush=True)
    low, high, n_prices = price_span([C.FIT_WINDOW, C.REPLAY_WINDOW, C.OOD_WINDOW])
    origin = low // C.LOBSTER_TICK - 200
    levels = int(high // C.LOBSTER_TICK - origin + 400)
    panel = {
        "hold": scripted_h["hold"],
        "fixed": scripted_h["fixed"],
        "as": scripted_h["as"],
        "ppo_jepa": learned_h["ppo_jepa"][0],
        "planner": learned_h["planner"][0],
    }
    replay = run_panel_safe(panel, C.REPLAY_WINDOW, origin, levels)
    ood = run_panel_safe(panel, C.OOD_WINDOW, origin, levels)

    checks = {
        "far_quote": far_quote_check(kernel, marks),
        "as_hawkes": {"chosen": list(as_h), "grid": as_table_h},
        "as_poisson": {"chosen": list(as_p), "grid": as_table_p},
        "lin_hawkes": {"chosen": list(lin_h), "grid": lin_table_h},
        "jepa_rank": [probe["latent"] for probe in learned_h["probes"]],
        "no_vicreg_rank": ablations["no_vicreg"]["latent"],
        "capacity_rejects_hawkes": sum(int(hawkes_eval[name]["per_seed"][i]["capacity_rejects"] or 0) for name in hawkes_eval for i in range(5)),
        "price_messages": int(n_prices),
        "levels": levels,
    }
    versions = {
        "numpy": np.__version__,
        "torch": torch.__version__,
        "python_threads": 4,
    }
    payload.update({
        "hawkes_eval": hawkes_eval,
        "poisson_eval": pois_eval,
        "families": families,
        "ablations": {name: {"fill": item["fill"], "ahead": item["ahead"], "dmid": item["dmid"], "latent": item["latent"]} for name, item in ablations.items()},
        "probes_hawkes": [{
            "fill": item["fill"], "ahead": item["ahead"], "dmid": item["dmid"], "latent": item["latent"],
            "fill_base_rate": item["fill_base_rate"],
        } for item in learned_h["probes"]],
        "probes_poisson": [{
            "fill": item["fill"], "ahead": item["ahead"], "dmid": item["dmid"], "latent": item["latent"],
            "fill_base_rate": item["fill_base_rate"],
        } for item in learned_p["probes"]],
        "curves": learned_h["curves"],
        "sensitivity": sensitivity,
        "replay": replay,
        "ood_replay": ood,
        "checks": checks,
        "versions": versions,
        "seconds": time.time() - started,
        "spec_commit": "156940cae101b48aead9350951c4d79e69bf3c1c",
    })
    save(payload)
    write_outputs(payload, ROOT)
    print(f"done in {payload['seconds']:.1f}s", flush=True)


def run_panel_safe(agents, window, origin, levels):
    from research.replay import run_panel
    try:
        return run_panel(agents, window[0], window[1], origin, levels)
    except Exception as exc:
        return {"error": str(exc)}


if __name__ == "__main__":
    main()
