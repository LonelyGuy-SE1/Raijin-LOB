# Critique log

This file answers the independent review of PR 45 and records what the rerun actually shows. Hypotheses were committed in `453a05b` before these results. The primary test is a paired t-test. Holm is applied once across all twelve confirmatory tests.

## Response to the review

### B1. Unconverged probes

Fixed. Every representation now uses the same standardized solver: scikit-learn `LogisticRegression` with L-BFGS for fills, and `Ridge` for queue position and the mid move. A unit test checks that the logistic probe is deterministic on a fixed seed. On non-overlapping future windows the episode-mean fill AUCs are raw 0.527, autoencoder 0.527, JEPA context 0.537, JEPA predictor 0.535. The confirmatory differences are about +0.008 with paired t p-values 0.37 and 0.49. H1 on fills is not supported. The earlier +0.016 was an optimizer artifact, and the corrected test does not restore it. Queue-ahead and mid-move differences are also not supported. The mid-move comparison against the autoencoder goes the other way (difference -0.013, unadjusted p 0.003, Holm p 0.033).

### B2. Ten evaluation episodes

Fixed. Each agent is scored on 240 shared episodes, twelve for each of 20 training seeds. The paired unit is the seed-level mean. Join is 19.1 [13.6, 24.6], fixed is 8.3 [6.0, 10.7], raw PPO is 35.5 [24.1, 46.9]. The old ranking that put fixed above join does not survive.

### B3. Untrained PPO and a broken Avellaneda-Stoikov grid

Fixed in the design. PPO uses 600 updates of 160 steps, 96,000 environment steps, 100 times the previous budget. Learning curves are saved. The action set includes improving the touch by one or two ticks. An unchanged quote stays in the queue. Avellaneda-Stoikov is retuned on 20 training episodes over gamma in {0.001, 0.003, 0.01, 0.03, 0.1} and k in {1.0, 1.5, 4.0}, separately on each flow. On the Hawkes flow the chosen cell is gamma 0.01, k 1.5. Gamma 0.001 is in the grid and is not the winner. Mid changes that enter sigma are clipped at five ticks.

After that training, raw PPO (35.5), the autoencoder PPO (38.8), the three-feature PPO (38.9), and the JEPA PPO (41.3) all beat join (19.1) and Avellaneda-Stoikov (6.2). JEPA PPO minus Avellaneda-Stoikov is +35.1, Holm p 1.4e-5, Cohen dz 1.56. That comparison is supported. JEPA PPO minus raw PPO is +5.8, p 0.33, not supported. The planner is worse than raw PPO by 31.1 ticks, unadjusted p 2e-5, Holm p 2e-4. The hypothesis asked whether the planner is better, so the verdict is not supported, and the estimate is a significant loss.

### B4. Bootstrap p-values and split Holm families

Fixed. The primary p-value is the paired t-test. Holm covers the twelve tests in HYPOTHESES.md as one family. Effect sizes are paired Cohen dz. The word "pre-registered" is not used. The list was committed before this run.

### B5. Hawkes fit

Partly fixed, and the remainder is reported. Events closer than 1 ms are dropped before the likelihood. Five L-BFGS-B starts were run for 40 iterations. Every start stopped at the iteration limit, and the decay sits on the upper bound of 40 per second. The likelihood slice at beta 10, 20, and 40 is 42132, -7229, and -15651, so the surface still prefers the fastest decay the bound allows. Two of 36 excitation entries sit on the alpha bound. Collapsed-time KS is 0.082 (mean increment 1.027) and still rejects. Raw-timestamp KS is 0.417. Likelihood still beats Poisson, by 0.895 nats per collapsed event, down from 2.31 on the uncollapsed bursts. State-dependent multipliers estimated on the fit window are small: cancel power -0.04, limit power 0.06, market power 0, spread power 0.25. Empty-side replenishment is 2.9 percent of simulated events and spread-cap repairs are 1.3 percent. The book still repairs itself. The fit is not an interior, converged Hawkes model of this tape.

### B6. Learnable structure

The intensity is now multiplied by those queue and spread factors, and quotes can rest inside the spread and keep their queue place. The probe results say this was not enough for the latent to beat raw features. The policy results say a trained PPO can beat the scripted rules, and that giving it the JEPA latent does not produce a reliable further gain.

### B7. Overlapping JEPA windows

Fixed. The target window has the same length as the context and starts after the context ends. The primary lead is 8 steps. Leads of 0 and 16, also non-overlapping, are ablation rows. Fill AUC is 0.549 at lead 0, 0.535 at the primary lead, and 0.520 at lead 16. Prediction gets weakly harder as the gap grows, and none of these AUCs is far from one half.

### B8. Related work

A related-work section is in `paper/main.tex`. It cites Avellaneda-Stoikov, Spooner et al., Gasperov and Kostanjcar, El Karmi, the queue-reactive model, state-dependent Hawkes, Bacry et al., Hawkes, Ogata, ABIDES, ABIDES-Gym, mbt_gym, JAX-LOB, I-JEPA, VICReg, PPO, Stock-JEPA, and Market-Conditioned JEPA. Those identifiers were checked against the arXiv API or Crossref before they were written down. The novelty sentence is now the question the experiment can answer, not a claim that nobody else has asked it.

### Minor points

The reproduce command downloads the AAPL sample when `data/lobster/` is empty. It tries both Hugging Face directory layouts. Ablations are one training seed and 20 probe episodes, and they are outside the Holm family. Replay was not rerun; the previous 1331/3997 touch match still stands, and it is not used as evidence. The linear rule again selects zero skew, so it matches join, and both rows are shown because that is what the grid chose. The `seconds` field in `results.json` is 247 because this process reloaded the 120 PPO checkpoints. The training pass that wrote those checkpoints took about 80 minutes on 4 cores.

## What the evidence implies

A long PPO run on this book beats join and Avellaneda-Stoikov. A 16-dimensional JEPA latent does not beat raw features on fills, queue position, or the mid move once the probe is converged and the target window does not overlap the context. Latent PPO is statistically tied with raw PPO (point estimate +5.8 ticks, p 0.33). The action-conditioned planner, which is the piece that actually uses the predictor, is reliably worse than raw PPO. Turning the regime split, the orthogonality penalty, the cliff hinge, or the action input off does not move fill AUC by more than about one point. Removing VICReg drops the effective rank from about 9.4 to 3.7 without improving the probe. The state-dependent factors estimated from this one morning are weak, the decay estimate is on the boundary, and the time-rescaling test still rejects. There is not, in this sample and this model, a latent of the book's future that a linear probe or a planner can use better than the features the PPO already sees.
