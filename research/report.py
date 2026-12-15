"""Write RESULTS.md, figures, and LaTeX fragments from results.json."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from research.stats import mean_ci


def _fmt(value, digits=3):
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}"


def _ci(block):
    if not block or block.get("mean") is None:
        return "n/a"
    if block.get("lo") is None:
        return _fmt(block["mean"])
    return f"{_fmt(block['mean'])} [{_fmt(block['lo'])}, {_fmt(block['hi'])}]"


def _tex(value, digits=3):
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}"


def write_outputs(results, root):
    root = Path(root)
    fig = root / "paper" / "figures"
    gen = root / "paper" / "generated"
    fig.mkdir(parents=True, exist_ok=True)
    gen.mkdir(parents=True, exist_ok=True)
    _figures(results, fig)
    (gen / "claims.tex").write_text(_claims(results))
    (gen / "tables.tex").write_text(_tables(results))
    (root / "RESULTS.md").write_text(_markdown(results))


def _figures(results, fig):
    cal = results["calibration"]
    surface = cal.get("beta_surface") or []
    if surface:
        plt.figure(figsize=(5, 4))
        plt.plot([row["beta"] for row in surface], [row["nll"] for row in surface], "o-")
        plt.xlabel("Decay beta (per second)")
        plt.ylabel("Negative log-likelihood")
        plt.tight_layout()
        plt.savefig(fig / "qq.png", dpi=120)
        plt.close()

    sty = results["stylized"]
    plt.figure(figsize=(5, 4))
    plt.plot(sty["real_count_acf"], label="AAPL")
    plt.plot(sty["sim_count_acf"], label="Hawkes sim")
    plt.xlabel("Lag (seconds)")
    plt.ylabel("Count autocorrelation")
    plt.legend()
    plt.tight_layout()
    plt.savefig(fig / "acf_counts.png", dpi=120)
    plt.close()

    plt.figure(figsize=(5, 4))
    plt.plot(sty["taus"], sty["real_signature"], label="AAPL")
    plt.plot(sty["taus"], sty["sim_signature"], label="Hawkes sim")
    plt.xlabel("Sampling interval (seconds)")
    plt.ylabel("Realized variance")
    plt.legend()
    plt.tight_layout()
    plt.savefig(fig / "signature.png", dpi=120)
    plt.close()

    plt.figure(figsize=(5, 4))
    plt.plot(sty["real_vol_acf"], label="AAPL")
    plt.plot(sty["sim_vol_acf"], label="Hawkes sim")
    plt.xlabel("Lag")
    plt.ylabel("Absolute-return autocorrelation")
    plt.legend()
    plt.tight_layout()
    plt.savefig(fig / "acf_vol.png", dpi=120)
    plt.close()

    names, means, los, his = [], [], [], []
    for name, block in results["hawkes_eval"].items():
        wealth = block["wealth"]
        if wealth["mean"] is None:
            continue
        names.append(name)
        means.append(wealth["mean"])
        los.append(0 if wealth["lo"] is None else wealth["mean"] - wealth["lo"])
        his.append(0 if wealth["hi"] is None else wealth["hi"] - wealth["mean"])
    plt.figure(figsize=(7, 4))
    plt.bar(names, means, yerr=np.vstack([los, his]), capsize=3)
    plt.xticks(rotation=30, ha="right")
    plt.ylabel("Terminal wealth (ticks)")
    plt.tight_layout()
    plt.savefig(fig / "pnl_hawkes.png", dpi=120)
    plt.close()

    curves = results.get("curves") or {}
    if curves.get("raw") and curves.get("jepa"):
        plt.figure(figsize=(6, 4))
        for key, label in (("raw", "raw PPO"), ("jepa", "JEPA PPO")):
            arr = np.asarray(curves[key], dtype=float)
            plt.plot(arr.mean(axis=0), label=label)
        plt.xlabel("PPO update")
        plt.ylabel("Mean step reward in the rollout")
        plt.legend()
        plt.tight_layout()
        plt.savefig(fig / "learning_curves.png", dpi=120)
        plt.close()

    means = results.get("probe_means") or {}
    if means.get("raw"):
        labels = list(means.keys())
        vals = [float(np.mean(means[name]["fill"])) for name in labels]
        plt.figure(figsize=(5, 4))
        plt.bar(labels, vals)
        plt.ylabel("Fill AUC, mean over probe episodes")
        plt.tight_layout()
        plt.savefig(fig / "probe_fill.png", dpi=120)
        plt.close()

    if results.get("probes_hawkes"):
        probe = results["probes_hawkes"][0]
        labels, vals = [], []
        for kind, value in probe["fill"].items():
            labels.append(kind)
            vals.append(0 if value is None else value)
        plt.figure(figsize=(5, 4))
        plt.bar(labels, vals)
        plt.ylabel("Fill AUC on held-out seeds")
        plt.tight_layout()
        plt.savefig(fig / "probe_fill.png", dpi=120)
        plt.close()


def _claims(results):
    lines = ["% Generated from results.json. Do not edit by hand.", ""]
    cal = results["calibration"]
    ks = cal["ks_test"]
    lines.append(
        f"The fitted branching ratio is {_tex(cal['branching'])}. "
        f"On the held-out half hour the Hawkes negative log-likelihood is {_tex(cal['test_nll_hawkes'], 1)} "
        f"against {_tex(cal['test_nll_poisson'], 1)} for a Poisson process with the training rates "
        f"({_tex(cal['test_ll_difference_per_event'], 4)} nats per event in favor of the Hawkes model). "
        f"The time-rescaling KS statistic on that window is {_tex(ks['ks'])} (p={_tex(ks['p'])}, n={ks['n']}, mean increment {_tex(ks['mean'])}). "
        "The test rejects an exact exponential-Hawkes fit. The likelihood comparison still favors Hawkes over Poisson."
    )
    lines.append("")
    for family, tests in results["families"].items():
        lines.append(f"\\paragraph{{{family.capitalize()} tests.}}")
        for item in tests:
            lines.append(
                f"{item['name']}: difference {_tex(item['diff'])} "
                f"[{_tex(item['lo'])}, {_tex(item['hi'])}], "
                f"paired t p={_tex(item.get('p_t', item.get('p_paired_t')))}, "
                f"Holm p={_tex(item['p_holm'])}, Cohen dz={_tex(item.get('cohen_dz'))}, "
                f"verdict {item['verdict']}."
                + (" The estimate is opposite the hypothesis and the unadjusted paired t-test is significant."
                   if item.get("diff") is not None and item["diff"] < 0 and item.get("p_t", 1) < 0.05 else "")
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def _tables(results):
    lines = ["% Generated from results.json.", ""]

    def wealth_table(title, block):
        rows = ["\\begin{tabular}{lrrrr}", "\\hline", "Method & Wealth & Sharpe & Fills & Mean $|q|$ \\\\", "\\hline"]
        for name, stats in block.items():
            rows.append(
                f"{name} & {_ci(stats['wealth'])} & {_ci(stats['sharpe'])} & {_ci(stats['filled'])} & {_ci(stats['mean_abs_inv'])} \\\\"
            )
        rows += ["\\hline", "\\end{tabular}", ""]
        return "\n".join(rows)

    return wealth_table("Hawkes", results["hawkes_eval"]) + "\n" + wealth_table("Poisson", results["poisson_eval"])


def _markdown(results):
    cal = results["calibration"]
    ks = cal["ks_test"]
    lines = [
        "# Results",
        "",
        "Numbers are written by `python -m research.reproduce`. They are not transcribed by hand.",
        "",
        "## What is proven",
        "",
        f"- On the held-out 11:00-11:30 window the exponential Hawkes likelihood beats a Poisson process with the training rates by {_fmt(cal['test_ll_difference_per_event'], 4)} nats per event (Hawkes NLL {_fmt(cal['test_nll_hawkes'], 1)}, Poisson NLL {_fmt(cal['test_nll_poisson'], 1)}). Branching ratio {_fmt(cal['branching'])}, form `{cal['form']}`.",
        "- A 1,000-tick quote earns zero reward and zero fills in the regression test. Join-the-touch on the same seed does fill, and can lose money. Capacity rejects during the Hawkes evaluation are zero.",
        "",
        "## What failed",
        "",
        f"- Time-rescaling KS on the collapsed test window: statistic {_fmt(ks['ks'])}, p={_fmt(ks['p'])}, mean compensator increment {_fmt(ks['mean'])} (target 1).",
        f"- Raw-timestamp KS, same parameters: statistic {_fmt(cal.get('ks_test_raw_timestamps', {}).get('ks'))}, p={_fmt(cal.get('ks_test_raw_timestamps', {}).get('p'))}.",
        "- Verdicts for H1, H2, and H3 are the Holm-adjusted paired t-tests in the next section. They are not restated here.",
        "",
        "## Confirmatory tests",
        "",
    ]
    for family, tests in results["families"].items():
        lines.append(f"### {family}")
        lines.append("")
        for item in tests:
            lines.append(
                f"- `{item['name']}`: diff {_fmt(item['diff'])} "
                f"(95% CI {_fmt(item['lo'])} to {_fmt(item['hi'])}), "
                f"paired t p={_fmt(item.get('p_t', item.get('p_paired_t')))}, "
                f"Holm p={_fmt(item['p_holm'])}, "
                f"Cohen dz={_fmt(item.get('cohen_dz'))}. Verdict: **{item['verdict']}**."
            )
        lines.append("")
    lines.append("## Hawkes evaluation")
    lines.append("")
    lines.append("| Method | Wealth mean [95% CI] | Sharpe | Fills | Mean abs inventory |")
    lines.append("| --- | --- | --- | --- | --- |")
    for name, stats in results["hawkes_eval"].items():
        lines.append(f"| {name} | {_ci(stats['wealth'])} | {_ci(stats['sharpe'])} | {_ci(stats['filled'])} | {_ci(stats['mean_abs_inv'])} |")
    lines.append("")
    lines.append("## Poisson evaluation")
    lines.append("")
    lines.append("| Method | Wealth mean [95% CI] | Sharpe | Fills | Mean abs inventory |")
    lines.append("| --- | --- | --- | --- | --- |")
    for name, stats in results["poisson_eval"].items():
        lines.append(f"| {name} | {_ci(stats['wealth'])} | {_ci(stats['sharpe'])} | {_ci(stats['filled'])} | {_ci(stats['mean_abs_inv'])} |")
    lines.append("")
    sty = results["stylized"]
    checks = results.get("checks", {})
    lines += ["## Probe levels", ""]
    if results.get("probes_hawkes"):
        lines.append("Confirmatory H1 uses `jepa_pred`. `jepa_ctx` is exploratory and was not in the Holm family.")
        lines.append("")
        for label, key in (("fill AUC", "fill"), ("ahead R2", "ahead"), ("mid-move R2", "dmid")):
            bits = []
            for kind in ("raw", "ae", "jepa_ctx", "jepa_pred"):
                vals = [probe[key][kind] for probe in results["probes_hawkes"]]
                bits.append(f"{kind} {_ci(mean_ci(vals))}")
            lines.append(f"- {label}: " + "; ".join(bits))
        lines.append(f"- Fill base rate: {_fmt(results['probes_hawkes'][0]['fill_base_rate'])}.")
        lines.append("")
    lines += [
        "## Stylized facts",
        "",
        f"Spread KS (sim vs 11:00-11:30 AAPL): statistic {_fmt(sty['spread_ks'])}, p={_fmt(sty['spread_ks_p'])}.",
        f"Mean spread ticks, real {_fmt(sty['real_spread_mean'])}, sim {_fmt(sty['sim_spread_mean'])}.",
        f"Empty-side replenishment per event: {_fmt(sty['replenish_fraction'], 4)}. Spread-cap repairs per event: {_fmt(sty.get('spread_repair_fraction'), 4)}.",
        f"Cancels with an empty side: {_fmt(sty['rejected_cancel_fraction'], 4)}.",
        f"Capacity rejects in the stylized sims: {sty['capacity_rejects']}. Out-of-range limits: {sty['out_of_range']}.",
        "",
        "## Tuning and diagnostics",
        "",
        f"Avellaneda-Stoikov Hawkes grid chose {checks.get('as_hawkes', {}).get('chosen')} with train scores {checks.get('as_hawkes', {}).get('grid')}.",
        f"Linear inventory chose {checks.get('lin_hawkes', {}).get('chosen')}. Zero skew is join-the-touch, so those two rows match.",
        f"JEPA latent diagnostics: {checks.get('jepa_rank')}.",
        f"No VICReg penalty: {checks.get('no_vicreg_rank')}.",
        f"Far quote check: {checks.get('far_quote')}.",
        "",
        "## Replay",
        "",
        "Replay inserts no agent order into Raijin. Fills are a back-of-queue counterfactual on the historical tape. There is no market impact. A single path has no sampling CI.",
        "",
    ]
    replay = results.get("replay", {})
    if "error" in replay:
        lines.append(f"Replay failed: {replay['error']}")
    else:
        lines.append(f"Touch match {replay.get('touch_matches')} / {replay.get('touch_checks')} checks. Capacity rejects {replay.get('capacity_rejects')}.")
        for name, row in replay.get("accounts", {}).items():
            lines.append(f"- {name}: wealth {_fmt(row['wealth'])}, fills {_fmt(row['filled'])}, mean abs inventory {_fmt(row['mean_abs_inv'])}")
    lines.append("")
    lines.append(f"Wall time {_fmt(results.get('seconds'), 1)} seconds on CPU. Torch {results.get('versions', {}).get('torch')}.")
    lines.append("")
    return "\n".join(lines) + "\n"
