# Results

Numbers are written by `python -m research.reproduce`. They are not transcribed by hand.

## What is proven

- On the held-out 11:00-11:30 window the exponential Hawkes likelihood beats a Poisson process with the training rates by 0.8951 nats per event (Hawkes NLL -6389.4, Poisson NLL 7018.9). Branching ratio 0.622, form `full`.
- A 1,000-tick quote earns zero reward and zero fills in the regression test. Join-the-touch on the same seed does fill, and can lose money. Capacity rejects during the Hawkes evaluation are zero.

## What failed

- Time-rescaling KS on the collapsed test window: statistic 0.082, p=0.000, mean compensator increment 1.027 (target 1).
- Raw-timestamp KS, same parameters: statistic 0.417, p=0.000.
- Verdicts for H1, H2, and H3 are the Holm-adjusted paired t-tests in the next section. They are not restated here.

## Confirmatory tests

### confirmatory

- `fill:jepa_pred>raw`: diff 0.008 (95% CI -0.010 to 0.026), paired t p=0.374, Holm p=1.000, Cohen dz=0.204. Verdict: **not supported**.
- `fill:jepa_pred>ae`: diff 0.008 (95% CI -0.016 to 0.032), paired t p=0.494, Holm p=1.000, Cohen dz=0.156. Verdict: **not supported**.
- `ahead:jepa_pred>raw`: diff 0.004 (95% CI -0.018 to 0.025), paired t p=0.738, Holm p=1.000, Cohen dz=0.076. Verdict: **not supported**.
- `ahead:jepa_pred>ae`: diff -0.010 (95% CI -0.023 to 0.004), paired t p=0.156, Holm p=1.000, Cohen dz=-0.330. Verdict: **not supported**.
- `dmid:jepa_pred>raw`: diff -0.003 (95% CI -0.033 to 0.028), paired t p=0.855, Holm p=1.000, Cohen dz=-0.041. Verdict: **not supported**.
- `dmid:jepa_pred>ae`: diff -0.013 (95% CI -0.021 to -0.005), paired t p=0.003, Holm p=0.033, Cohen dz=-0.750. Verdict: **not supported**.
- `ppo_jepa>ppo_raw`: diff 5.779 (95% CI -6.317 to 17.875), paired t p=0.330, Holm p=1.000, Cohen dz=0.224. Verdict: **not supported**.
- `ppo_jepa>as`: diff 35.096 (95% CI 24.581 to 45.611), paired t p=0.000, Holm p=0.000, Cohen dz=1.562. Verdict: **supported**.
- `planner>ppo_raw`: diff -31.112 (95% CI -42.571 to -19.653), paired t p=0.000, Holm p=0.000, Cohen dz=-1.309. Verdict: **not supported**.
- `planner>as`: diff -0.958 (95% CI -9.580 to 7.663), paired t p=0.818, Holm p=1.000, Cohen dz=-0.054. Verdict: **not supported**.
- `latent_advantage_hawkes>poisson`: diff 6.042 (95% CI -12.021 to 24.105), paired t p=0.492, Holm p=1.000, Cohen dz=0.157. Verdict: **not supported**.
- `planner_advantage_hawkes>poisson`: diff 4.857 (95% CI -16.825 to 26.540), paired t p=0.644, Holm p=1.000, Cohen dz=0.108. Verdict: **not supported**.

## Hawkes evaluation

| Method | Wealth mean [95% CI] | Sharpe | Fills | Mean abs inventory |
| --- | --- | --- | --- | --- |
| hold | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| fixed | 8.310 [5.961, 10.659] | 0.104 [0.086, 0.123] | 2.608 [2.361, 2.856] | 0.727 [0.662, 0.792] |
| join | 19.100 [13.632, 24.568] | 0.167 [0.137, 0.198] | 6.167 [5.843, 6.490] | 1.370 [1.282, 1.457] |
| as | 6.194 [0.844, 11.544] | 0.084 [0.046, 0.121] | 8.492 [8.049, 8.934] | 1.138 [1.063, 1.214] |
| lin | 19.100 [13.632, 24.568] | 0.167 [0.137, 0.198] | 6.167 [5.843, 6.490] | 1.370 [1.282, 1.457] |
| ppo_raw | 35.510 [24.099, 46.922] | 0.208 [0.166, 0.249] | 6.379 [5.631, 7.128] | 1.963 [1.774, 2.152] |
| ppo_ae | 38.758 [28.188, 49.329] | 0.216 [0.178, 0.253] | 7.133 [6.276, 7.991] | 1.777 [1.570, 1.983] |
| ppo_jepa | 41.290 [32.667, 49.912] | 0.233 [0.193, 0.272] | 5.808 [4.963, 6.653] | 1.943 [1.719, 2.167] |
| ppo_gk | 38.900 [27.585, 50.215] | 0.217 [0.183, 0.251] | 6.487 [5.591, 7.384] | 1.947 [1.722, 2.172] |
| planner | 5.805 [0.241, 11.369] | 0.108 [0.077, 0.139] | 3.452 [2.844, 4.060] | 1.030 [0.860, 1.200] |

## Poisson evaluation

| Method | Wealth mean [95% CI] | Sharpe | Fills | Mean abs inventory |
| --- | --- | --- | --- | --- |
| planner | 19.736 [9.843, 29.629] | 0.161 [0.121, 0.200] | 3.762 [3.052, 4.471] | 1.189 [0.932, 1.446] |
| fixed | 13.660 [9.537, 17.784] | 0.167 [0.133, 0.202] | 2.554 [2.353, 2.755] | 0.738 [0.667, 0.809] |
| join | 26.698 [21.439, 31.957] | 0.222 [0.196, 0.247] | 6.638 [6.469, 6.806] | 1.298 [1.204, 1.392] |
| as | 24.038 [17.572, 30.503] | 0.189 [0.156, 0.222] | 10.346 [9.913, 10.779] | 1.316 [1.193, 1.440] |
| lin | 26.698 [21.439, 31.957] | 0.222 [0.196, 0.247] | 6.638 [6.469, 6.806] | 1.298 [1.204, 1.392] |
| ppo_raw | 55.671 [44.941, 66.401] | 0.284 [0.244, 0.324] | 6.942 [5.665, 8.219] | 2.070 [1.819, 2.321] |
| ppo_jepa | 55.408 [43.109, 67.708] | 0.283 [0.250, 0.316] | 6.254 [5.295, 7.213] | 2.200 [1.930, 2.470] |
| hold | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |

## Probe levels

## Stylized facts

Spread KS (sim vs 11:00-11:30 AAPL): statistic 0.084, p=0.000.
Mean spread ticks, real 17.090, sim 16.675.
Empty-side replenishment per event: 0.0288. Spread-cap repairs per event: 0.0126.
Cancels with an empty side: 0.0000.
Capacity rejects in the stylized sims: 0. Out-of-range limits: 0.

## Tuning and diagnostics

Avellaneda-Stoikov Hawkes grid chose [0.01, 1.5] with train scores [{'params': [0.001, 1.0], 'train_wealth': 14.25}, {'params': [0.001, 1.5], 'train_wealth': 10.25}, {'params': [0.001, 4.0], 'train_wealth': 6.075}, {'params': [0.003, 1.0], 'train_wealth': -0.15}, {'params': [0.003, 1.5], 'train_wealth': 10.575}, {'params': [0.003, 4.0], 'train_wealth': 3.775}, {'params': [0.01, 1.0], 'train_wealth': 14.95}, {'params': [0.01, 1.5], 'train_wealth': 20.325}, {'params': [0.01, 4.0], 'train_wealth': 18.25}, {'params': [0.03, 1.0], 'train_wealth': 11.925}, {'params': [0.03, 1.5], 'train_wealth': 7.35}, {'params': [0.03, 4.0], 'train_wealth': 17.1}, {'params': [0.1, 1.0], 'train_wealth': 11.175}, {'params': [0.1, 1.5], 'train_wealth': 14.0}, {'params': [0.1, 4.0], 'train_wealth': 10.525}].
Linear inventory chose [0, 0.0]. Zero skew is join-the-touch, so those two rows match.
JEPA latent diagnostics: {'mean_std': 1.08389134279911, 'min_std': 1.0374593027358114, 'effective_rank': 9.364407982631036, 'dim': 16}.
No VICReg penalty: {'mean_std': 1.1017341268359018, 'min_std': 1.029127336957925, 'effective_rank': 9.139324640026647, 'dim': 16}.
Far quote check: {'far_reward': 0.0, 'far_filled': 0.0}.

## Replay

Replay inserts no agent order into Raijin. Fills are a back-of-queue counterfactual on the historical tape. There is no market impact. A single path has no sampling CI.

Touch match None / None checks. Capacity rejects None.

Wall time 246.8 seconds on CPU. Torch 2.15.0+cpu.

