# Raijin-LOB

C++20 price-time limit order book, a Python binding, and a small research loop on top of it.

The loop that actually runs:

- Raijin matches limit, market, and cancel orders. A full price level or a full order pool is counted, and the research binding raises instead of dropping the order.
- A six-type exponential Hawkes flow (Ogata thinning) posts into that book. Cancels name a resting order. Marketable flow is an immediate-or-cancel at the exogenous touch, so the mid can move and a far quote is not filled by a sweep through empty ticks.
- A Gymnasium environment marks inventory to the exogenous mid and charges an inventory penalty. Fills are Raijin execution receipts.
- Baselines: hold, fixed one-tick offset, join the touch, Avellaneda-Stoikov on a four-point train-only grid, and a linear inventory skew.
- PyTorch PPO, a reconstruction autoencoder, and an action-conditioned JEPA (context encoder, EMA target, action-conditioned predictor, VICReg penalty). Policies are latent-state PPO and a one-step planner in the predicted latent.
- Calibration uses the public LOBSTER AAPL level-10 sample for 21 June 2012 (09:30-10:30 fit, later windows held out).

`RESULTS.md` and `paper/` are filled by the reproduce command. If a number is not in those files, it was not measured. A clean clone downloads the AAPL sample from the public Hugging Face dataset `totalorganfailure/lobster-data` the first time `python -m research.reproduce` runs. If the files are already under `data/lobster/`, nothing is downloaded.

## Build

C++ tests, the default, do not need Python:

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++
cmake --build build -j
./build/raijin_tests
```

Python module:

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++ \
  -DRAIJIN_PYTHON=ON -Dpybind11_DIR="$(python -c 'import pybind11; print(pybind11.get_cmake_dir())')"
cmake --build build -j
PYTHONPATH=build:. python -m pytest tests/py -q
PYTHONPATH=build:. python -m research.reproduce
```

Dependencies are pinned in `requirements.txt`. The reproduce command downloads nothing if `data/lobster/` already contains the AAPL sample. It refits the Hawkes model and retrains every seed.

## Layout

| Path | Role |
| --- | --- |
| `include/core`, `src/core` | Matcher |
| `src/bindings.cpp` | pybind11 module `raijin_core` |
| `research/book.py` | Binding wrapper |
| `research/flow.py` | Hawkes generator and state-aware feeder |
| `research/calibrate.py` | Likelihood, KS, marks |
| `research/env.py` | Gymnasium environment |
| `research/baselines.py` | Hold, fixed, join, Avellaneda-Stoikov, linear skew |
| `research/agents.py` | PPO |
| `research/jepa.py` | JEPA, autoencoder, planner |
| `research/replay.py` | Historical tape, no market impact |
| `research/eval.py`, `research/stats.py` | Episodes, intervals, Holm |
| `research/reproduce.py` | One command for the tables and figures |

## Future work

The README in commit `156940cae101b48aead9350951c4d79e69bf3c1c` proposed a regime-conditioned latent, an orthogonality constraint between regime and microstructure, contrastive losses at liquidity cliffs, and evaluation on held-out families of opponent policies. None of that is implemented. A state-dependent Hawkes intensity, sweeping market orders, and a multi-day tape are also open. The Gasperov and Kostanjcar SAC controller is not reproduced; the run uses a PPO agent on a reduced feature set under the same budget as the other policies.

## License

[GNU GPL v3](LICENSE).
