# Critique log

Each pass tries to break the claim that was just produced. Fixes that landed before the recorded run are marked as fixed. Findings that survive are left as limits on what RESULTS.md is allowed to say.

## 1. Simulator and calibration

Attack. A Hawkes feed that cancels fresh ids never trades, the mid never moves, and a full price level used to drop orders without a hard failure. A likelihood fit on the training window can look good while the test compensator is wrong. Empty-book markets can fill a quote that was posted 1,000 ticks away.

Fix, before the recorded run. Ogata's rejected proposals now advance the clock. The unit test checks that a one-dimensional exponential kernel reproduces its stationary rate within 20 percent and that the compensator increments average near 1. Cancels select a live id. Markets are immediate-or-cancel at the exogenous touch, so they do not walk across empty ticks. Strict capacity is on, and the stylized sims plus the Hawkes evaluation record zero capacity rejects. Empty sides and spreads wider than 30 ticks are repaired and counted.

What the attack still shows. The test-window KS statistic is 0.276 with p at the underflow of the test, and the mean compensator increment is 0.933 rather than 1. Predictive likelihood beats Poisson by 2.31 nats per event, so the excitation is real, but the kernel is not a correct model of the tape. Spread-cap repairs fire on 1.3 percent of simulated events and empty-side replenishment on 2.5 percent. The intensity does not depend on the book. Those are limits, not footnotes that cancel the likelihood result.

## 2. Environment

Attack. The old reward paid a far quote because fills did not depend on distance. Marking to a mid that the agent's own far quote sets is the same hack in a real book. Using the whole-episode variance in Avellaneda-Stoikov would leak the future.

Fix. The regression test posts 1,000 ticks behind the touch: filled volume 0, reward 0. The same seed joining the touch fills 2 and has reward about -19.7, so trading is not free money. The mark strips the agent's size. Sigma is the trailing variance rate inside the episode. Inventory is capped at 5. Fees and latency are off in the main table and on only in the sensitivity block.

What remains. The spread cap and the touch-only market order are part of the environment the agent trains in. A policy can exploit the repair orders. We did not prove that it does not.

## 3. Baselines

Attack. An untuned Avellaneda-Stoikov loss is an unfair win. A linear rule that copies join double-counts a baseline. The Gasperov and Kostanjcar controller was SAC for a million steps on a different book. Calling a small PPO "their method" would be false.

What we did. The Hawkes grid is gamma in {0.05, 0.2} and k in {1.5, 4.0}, scored on train seeds 0 and 1 only. All four cells have positive train wealth (34 to 43.5). The chosen cell is (0.05, 1.5). Join's train wealth on that same protocol is 47.5, so the grid is not a collapsed negative region, and it still loses to join on the training seeds. We did not retune after seeing the test table, where fixed spread (17.9) beats Avellaneda-Stoikov (1.45). The linear grid selects base 0 and kappa 0, which is join. The table shows both rows because that is the tuned outcome, not because two different policies tied by accident. The three-feature PPO is an approximation of the 2022 information set under our budget. It is not their SAC run and it is not in the confirmatory family.

## 4. JEPA

Attack. A constant latent plus a probe can look fine if we only report a difference. An action-conditioned predictor that ignores the action, a collapsed covariance, or a probe fit on the test seeds would all fake H1. The queue target was supposed to be the point of the latent.

What the probes show. Five encoder seeds, probe seeds 50-54, not the policy eval seeds. Fill base rate 0.12. Mean fill AUC: raw 0.53, autoencoder 0.53, predicted latent 0.55, context latent 0.63. The confirmatory comparison is the predicted latent, and it beats raw and the autoencoder on the pre-registered bootstrap Holm test (Holm p 0.026 and 0.040). The paired t p-values are 0.072 and 0.135, so the fill result does not survive the t test. Absolute AUC gains are about one to two points. The context latent, which was not pre-registered, is the one with a 0.10 AUC gap. The predictor does not improve fill prediction over the encoder. Ahead-volume R^2 is 0.19 for raw features and 0.17 for the predicted latent. The difference is negative and the interval excludes zero. H1 fails for queue position. Mid-move R^2 is 0.006 for the predicted latent and negative for raw features. The difference is tightly estimated and practically null.

Collapse. The five main latents have effective rank about 11 to 13 out of 16 and minimum standard deviation above 1. The no-VICReg ablation falls to effective rank 3.9. The penalty is doing something. It does not create a queue-position signal that raw features lack.

## 5. Policies and the flow ablation

Attack. Five seeds, a few hundred PPO updates, and a myopic planner can be declared winners by picking the seed or the metric. Wealth and the penalized return can rank methods differently. Hold at zero is a sanity check that must stay in the table.

What the table says. Every training seed is in the mean. Hold is exactly zero. Raw PPO on Hawkes has mean wealth -26.5. Latent PPO is -9.0. The difference of 17.5 has a bootstrap interval from -13 to 42 (Holm p 0.58). Avellaneda-Stoikov is 1.45. Latent PPO does not beat it. The planner's mean wealth is 11.2, which is 37.6 above raw PPO with a bootstrap interval from 7 to 68, Holm p 0.062. That is suggestive under the pre-registered cutoff of 0.05, not a supported win. The planner does not beat Avellaneda-Stoikov (difference 9.7, interval crosses zero). Under Poisson, raw PPO (18.0) beats latent PPO (8.5). The Hawkes-minus-Poisson advantage gap for latent PPO is 27 with an interval that crosses zero. The same gap for the planner is 42 with Holm p 0.058, again suggestive. H2 and H3 are not established.

Fixed spread is the best simple Hawkes rule in the main table (17.9) and its interval is above zero. That is a scripted result, not a learned one. The Gasperov-feature PPO mean is 14.4 with an interval above zero. It was not a confirmatory comparison. Sensitivity runs use one episode per seed and are exploratory.

## 6. Replay

Attack. If the reconstructed touch is wrong, a replay PnL is a number about a different book. Fractional fills from proportional cancels are not share lots. One path has no interval.

Measurement. Across the build, 1,331 of 3,997 touch checks match the LOBSTER file (about 33 percent). A separate check on the first 6,000 messages of the open matched 173 of 201 (about 86 percent), and the book then drifts because a level-10 message file is not a complete order-id history. Capacity rejects on the replay book are zero. Replay wealth is reported and is not used as evidence for any hypothesis. There is no market impact in the accounting. The 15:00-15:15 path is the same kind of object.

## 7. Reviewer 2

The confirmatory claims that survive are narrow. The Hawkes likelihood beats Poisson on a later half hour, and the time-rescaling test still rejects the kernel. The action-conditioned latent beats raw features and an autoencoder by a small fill-AUC margin on a bootstrap test that the paired t test does not reproduce, and it loses on queue position, which was the stated target. No learned policy beats Avellaneda-Stoikov or fixed spread at the pre-registered bar. The planner's edge over raw PPO is one Holm step short of the cutoff, on five seeds, after a few hundred PPO updates, inside a simulator that repairs its own spread. The historical book does not stay aligned with the tape. A reader who wants a trading result or a resolution of H2 will not find one. The paper should not be rewritten so that the context-latent AUC, the fixed-spread wealth, or the replay path becomes the headline after the fact.
