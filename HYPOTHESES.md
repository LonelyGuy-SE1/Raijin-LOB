# Hypotheses for the rerun

This file is the confirmatory list. It is committed before the results of this rerun. The tests below use the paired t-test as the primary test. Holm adjustment is applied once, across this whole list, not inside subgroups. Effect sizes are paired Cohen dz. A result is supported only when the estimate has the predicted sign and the Holm-adjusted paired t p-value is below 0.05. An estimate with the predicted sign whose unadjusted paired t p-value is below 0.05, but which does not survive Holm, is suggestive. Every other result is not supported.

The simulator is a state-dependent exponential Hawkes flow on the Raijin book. The JEPA target is a future window that does not overlap the context. Probes are standardized and optimized to convergence. PPO uses 100 times the previous environment-step budget. Evaluation uses 20 training seeds and at least 200 episodes per agent, with the same episode seeds for every agent. Inference for learned agents is paired across the 20 seed-level means.

## Confirmatory tests

1. Fill AUC: action-conditioned JEPA latent greater than raw features.
2. Fill AUC: action-conditioned JEPA latent greater than a reconstruction autoencoder.
3. Queue-ahead R²: JEPA latent greater than raw features.
4. Queue-ahead R²: JEPA latent greater than the autoencoder.
5. Mid-move R²: JEPA latent greater than raw features.
6. Mid-move R²: JEPA latent greater than the autoencoder.
7. Terminal wealth: PPO on the JEPA latent greater than PPO on raw features.
8. Terminal wealth: PPO on the JEPA latent greater than retuned Avellaneda-Stoikov.
9. Terminal wealth: the JEPA planner greater than PPO on raw features.
10. Terminal wealth: the JEPA planner greater than retuned Avellaneda-Stoikov.
11. The JEPA-PPO advantage over raw PPO is larger under the state-dependent Hawkes flow than under a Poisson flow with the same mean rates and the same state gate.
12. The planner advantage over raw PPO is larger under the Hawkes flow than under that Poisson flow.

## Reported, not in the Holm family

Ablation rows, with means and intervals: regime/micro split off, orthogonality penalty off, liquidity-cliff contrastive loss off, prediction lead in {0, 8, 16} steps (all non-overlapping), and a held-out opponent family that is absent from training. The Hawkes fit reports optimizer success, restarts, and the likelihood along the decay parameter. Stylized-fact and time-rescaling statistics are descriptive. Replay against the LOBSTER tape is a sanity check of book reconstruction, not evidence for the hypotheses.
