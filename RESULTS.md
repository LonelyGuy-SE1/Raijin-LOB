# Results

Numbers are written by `python -m research.reproduce`. They are not transcribed by hand.

## What is proven

- On the held-out 11:00-11:30 window the exponential Hawkes likelihood beats a Poisson process with the training rates by 2.3094 nats per event (Hawkes NLL -85670.8, Poisson NLL -10204.1). Branching ratio 0.667, form `full`.
- A 1,000-tick quote earns zero reward and zero fills in the regression test. Join-the-touch on the same seed does fill, and can lose money. Capacity rejects during the Hawkes evaluation are zero.

## What failed

- Time-rescaling KS on the test window rejects the fitted kernel: statistic 0.276, p=0.000, mean compensator increment 0.933 (target 1).
- H1 does not hold for queue position. The JEPA predictive latent has lower ahead-volume R^2 than raw features.
- H2 is not supported. Latent PPO does not beat raw PPO or Avellaneda-Stoikov. The planner's edge over raw PPO misses the Holm cutoff.
- H3 is not supported for latent PPO. The planner's Hawkes-minus-Poisson advantage is only suggestive.
- Message replay matches the LOBSTER touch on 1331 of 3997 checks, so replay wealth is not a faithful sim-to-real result.

## Pre-registered tests

### representation

- `fill:jepa_pred>raw`: diff 0.016 (95% bootstrap CI 0.007 to 0.030), bootstrap p=0.009, paired t p=0.072, Welch p=0.072, Holm p=0.026, Cohen dz=1.088. Verdict: **supported**.
- `fill:jepa_pred>ae`: diff 0.011 (95% bootstrap CI 0.001 to 0.021), bootstrap p=0.020, paired t p=0.135, Welch p=0.267, Holm p=0.040, Cohen dz=0.836. Verdict: **supported**.
- `ahead:jepa_pred>raw`: diff -0.019 (95% bootstrap CI -0.025 to -0.012), bootstrap p=0.000, paired t p=0.008, Welch p=0.008, Holm p=0.000, Cohen dz=-2.203. Verdict: **not supported**.
- `ahead:jepa_pred>ae`: diff -0.006 (95% bootstrap CI -0.013 to 0.002), bootstrap p=0.128, paired t p=0.191, Welch p=0.189, Holm p=0.128, Cohen dz=-0.703. Verdict: **not supported**.
- `dmid:jepa_pred>raw`: diff 0.023 (95% bootstrap CI 0.021 to 0.025), bootstrap p=0.000, paired t p=0.000, Welch p=0.000, Holm p=0.000, Cohen dz=8.541. Verdict: **supported**.
- `dmid:jepa_pred>ae`: diff 0.013 (95% bootstrap CI 0.011 to 0.017), bootstrap p=0.000, paired t p=0.001, Welch p=0.000, Holm p=0.000, Cohen dz=3.620. Verdict: **supported**.

### policy

- `ppo_jepa>ppo_raw`: diff 17.450 (95% bootstrap CI -13.150 to 42.250), bootstrap p=0.193, paired t p=0.332, Welch p=0.273, Holm p=0.578, Cohen dz=0.493. Verdict: **not supported**.
- `ppo_jepa>as`: diff -10.450 (95% bootstrap CI -31.650 to 7.300), bootstrap p=0.345, paired t p=0.412, Welch p=0.474, Holm p=0.690, Cohen dz=-0.410. Verdict: **not supported**.
- `planner>ppo_raw`: diff 37.600 (95% bootstrap CI 7.000 to 68.200), bootstrap p=0.015, paired t p=0.095, Welch p=0.037, Holm p=0.062, Cohen dz=0.975. Verdict: **suggestive**.
- `planner>as`: diff 9.700 (95% bootstrap CI -27.500 to 38.417), bootstrap p=0.569, paired t p=0.642, Welch p=0.511, Holm p=0.690, Cohen dz=0.225. Verdict: **not supported**.

### flow

- `latent_advantage_hawkes>poisson`: diff 26.950 (95% bootstrap CI -7.850 to 61.350), bootstrap p=0.143, paired t p=0.262, Welch p=0.190, Holm p=0.143, Cohen dz=0.584. Verdict: **not supported**.
- `planner_advantage_hawkes>poisson`: diff 42.050 (95% bootstrap CI 1.700 to 81.050), bootstrap p=0.029, paired t p=0.159, Welch p=0.081, Holm p=0.058, Cohen dz=0.773. Verdict: **suggestive**.

## Hawkes evaluation

| Method | Wealth mean [95% CI] | Sharpe | Fills | Mean abs inventory |
| --- | --- | --- | --- | --- |
| hold | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| fixed | 17.900 [6.099, 29.701] | 0.183 [0.082, 0.284] | 3.300 [1.871, 4.729] | 0.833 [0.254, 1.413] |
| join | 13.100 [-28.852, 55.052] | 0.088 [-0.176, 0.351] | 6.200 [4.990, 7.410] | 1.327 [0.520, 2.133] |
| as | 1.450 [-26.247, 29.147] | 0.035 [-0.159, 0.229] | 5.000 [3.839, 6.161] | 1.033 [0.457, 1.610] |
| lin | 13.100 [-28.852, 55.052] | 0.088 [-0.176, 0.351] | 6.200 [4.990, 7.410] | 1.327 [0.520, 2.133] |
| ppo_raw | -26.450 [-57.567, 4.667] | -0.148 [-0.448, 0.152] | 2.100 [0.377, 3.823] | 1.137 [0.275, 1.999] |
| ppo_jepa | -9.000 [-35.876, 17.876] | -0.014 [-0.497, 0.468] | 1.400 [-0.266, 3.066] | 0.650 [-0.110, 1.410] |
| planner | 11.150 [-16.566, 38.866] | 0.123 [-0.093, 0.339] | 4.600 [2.993, 6.207] | 1.197 [0.458, 1.935] |
| ppo_ae | 10.550 [-16.024, 37.124] | 0.110 [-0.143, 0.363] | 2.400 [0.102, 4.698] | 0.960 [-0.111, 2.031] |
| ppo_gk | 14.350 [2.769, 25.931] | 0.177 [0.013, 0.340] | 2.900 [0.440, 5.360] | 1.457 [-0.098, 3.012] |

## Poisson evaluation

| Method | Wealth mean [95% CI] | Sharpe | Fills | Mean abs inventory |
| --- | --- | --- | --- | --- |
| hold | 0.000 [0.000, 0.000] | n/a | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| fixed | 15.850 [6.536, 25.164] | 0.189 [0.060, 0.318] | 2.700 [1.661, 3.739] | 0.710 [0.186, 1.234] |
| join | 16.450 [2.910, 29.990] | 0.120 [-0.000, 0.241] | 5.700 [4.992, 6.408] | 1.213 [0.319, 2.108] |
| as | 18.050 [7.461, 28.639] | 0.192 [0.069, 0.314] | 5.000 [3.612, 6.388] | 0.627 [0.227, 1.027] |
| lin | 16.450 [2.910, 29.990] | 0.120 [-0.000, 0.241] | 5.700 [4.992, 6.408] | 1.213 [0.319, 2.108] |
| ppo_raw | 18.000 [1.337, 34.663] | 0.241 [0.141, 0.341] | 1.700 [0.340, 3.060] | 0.507 [0.111, 0.902] |
| ppo_jepa | 8.500 [-7.134, 24.134] | 0.153 [-0.069, 0.375] | 1.200 [0.072, 2.328] | 0.663 [0.088, 1.239] |
| planner | 13.550 [-15.297, 42.397] | 0.099 [-0.064, 0.261] | 1.700 [-0.292, 3.692] | 0.500 [-0.220, 1.220] |

## Probe levels

Confirmatory H1 uses `jepa_pred`. `jepa_ctx` is exploratory and was not in the Holm family.

- fill AUC: raw 0.531 [0.531, 0.531]; ae 0.536 [0.519, 0.553]; jepa_ctx 0.633 [0.624, 0.642]; jepa_pred 0.547 [0.528, 0.566]
- ahead R2: raw 0.189 [0.189, 0.189]; ae 0.177 [0.171, 0.183]; jepa_ctx 0.178 [0.169, 0.187]; jepa_pred 0.171 [0.160, 0.181]
- mid-move R2: raw -0.021 [-0.021, -0.021]; ae -0.012 [-0.013, -0.011]; jepa_ctx -0.008 [-0.012, -0.004]; jepa_pred 0.001 [-0.002, 0.005]
- Fill base rate: 0.120.

## Stylized facts

Spread KS (sim vs 11:00-11:30 AAPL): statistic 0.212, p=0.000.
Mean spread ticks, real 17.086, sim 14.595.
Empty-side replenishment per event: 0.0251. Spread-cap repairs per event: 0.0132.
Cancels with an empty side: 0.0000.
Capacity rejects in the stylized sims: 0. Out-of-range limits: 0.

## Tuning and diagnostics

Avellaneda-Stoikov Hawkes grid chose [0.05, 1.5] with train scores [{'params': [0.05, 1.5], 'train_wealth': 43.5}, {'params': [0.05, 4.0], 'train_wealth': 39.5}, {'params': [0.2, 1.5], 'train_wealth': 34.0}, {'params': [0.2, 4.0], 'train_wealth': 34.0}].
Linear inventory chose [0, 0.0]. Zero skew is join-the-touch, so those two rows match.
JEPA latent diagnostics: [{'mean_std': 1.3283128886303612, 'min_std': 1.0635438891437696, 'effective_rank': 11.216465935630827, 'dim': 16}, {'mean_std': 1.357182382596494, 'min_std': 1.0657370642416946, 'effective_rank': 11.754912859443436, 'dim': 16}, {'mean_std': 1.370265231186289, 'min_std': 1.124494951398381, 'effective_rank': 11.922878798420237, 'dim': 16}, {'mean_std': 1.3568627278968517, 'min_std': 1.0937025854221643, 'effective_rank': 11.863342078119386, 'dim': 16}, {'mean_std': 1.4118797158740781, 'min_std': 1.053547688163418, 'effective_rank': 12.756787907653115, 'dim': 16}].
No VICReg penalty: {'mean_std': 4.038684863489503, 'min_std': 2.1276538106367355, 'effective_rank': 3.8934137973068537, 'dim': 16}.
Far quote check: {'far_reward': 0.0, 'far_filled': 0.0, 'far_wealth': 0.0, 'join_filled': 2.0, 'join_reward': -19.690475056323194}.

## Replay

Replay inserts no agent order into Raijin. Fills are a back-of-queue counterfactual on the historical tape. There is no market impact. A single path has no sampling CI.

Touch match 1331 / 3997 checks. Capacity rejects 0.
- hold: wealth 0.000, fills 0.000, mean abs inventory 0.000
- fixed: wealth 113.500, fills 11.000, mean abs inventory 2.994
- as: wealth 209.500, fills 29.000, mean abs inventory 0.672
- ppo_jepa: wealth -8.500, fills 17.000, mean abs inventory 2.175
- planner: wealth 71.000, fills 18.000, mean abs inventory 2.044

Wall time 147.4 seconds on CPU. Torch 2.15.0+cpu.

