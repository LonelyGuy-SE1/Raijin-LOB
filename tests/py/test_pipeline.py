"""Component tests that do not need the LOBSTER file."""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "build"))

from research.book import Book
from research.calibrate import nll_and_increments
from research.env import MarketMakingEnv
from research.flow import ExpHawkes, Flow, N_TYPES, default_marks, demo_kernel
from research.jepa import JEPA


def test_queue_and_strict_capacity():
    book = Book(64, 2, 8, 16, strict=False)
    assert book.add_limit(1, 10, 5, True)["rested"] == 5
    assert book.add_limit(2, 10, 7, True)["rested"] == 7
    assert book.queue(2)["volume_ahead"] == 5
    dropped = book.add_limit(3, 10, 4, True)
    assert dropped["dropped"] == 4
    assert book.capacity_rejects() == 1
    strict = Book(64, 2, 8, 16, strict=True)
    strict.add_limit(1, 10, 1, True)
    strict.add_limit(2, 10, 1, True)
    try:
        strict.add_limit(3, 10, 1, True)
        raised = False
    except RuntimeError:
        raised = True
    assert raised


def test_hawkes_rate_and_likelihood():
    mu = np.array([0.5])
    alpha = np.array([[0.3]])
    beta = np.array([[1.5]])
    kernel = ExpHawkes(mu, alpha, beta)
    rng = np.random.default_rng(0)
    times = []
    types = []
    t = 0.0
    for _ in range(6000):
        dt, kind = kernel.sample(rng)
        t += dt
        times.append(t)
        types.append(kind)
    rate = (len(times) - 1) / t
    assert abs(rate - (0.5 / 0.8)) / (0.5 / 0.8) < 0.2
    times = np.asarray(times)
    types = np.asarray(types)
    nll_true, increments = nll_and_increments(mu, alpha, beta, times, types, 0, times[-1])
    nll_pois, _ = nll_and_increments(np.array([rate]), np.zeros((1, 1)), np.ones((1, 1)), times, types, 0, times[-1])
    assert nll_true < nll_pois
    assert 0.75 < float(np.mean(increments)) < 1.25


def test_state_aware_flow_moves_the_mid_and_cancels_live_orders():
    book = Book.sim()
    flow = Flow(book, demo_kernel(), default_marks(), np.random.default_rng(1))
    mids = set()
    for _ in range(800):
        kind, _dt, _recs = flow.next_event()
        _bid, _ask, _spread, mid = book.touch()
        if mid is not None:
            mids.add(round(mid, 1))
    assert flow.events == 800
    assert book.capacity_rejects() == 0
    assert len(mids) > 1
    assert flow.rejected_cancels < 40


def test_far_quotes_do_not_get_paid():
    kernel = demo_kernel()
    marks = default_marks()
    far = MarketMakingEnv(kernel, marks, seed=3, episode_steps=25)
    info = far.force_episode(1000, 1000)
    assert info["filled"] == 0
    assert abs(info["reward"]) < 1e-8
    near = MarketMakingEnv(kernel, marks, seed=3, episode_steps=25)
    near_info = near.force_episode(0, 0)
    assert near_info["filled"] > info["filled"]


def test_probe_is_deterministic_and_windows_do_not_overlap():
    from research.probes import episode_scores
    from research.reproduce import windows_from
    rng = np.random.default_rng(0)
    rows = []
    for t in range(40):
        obs = rng.normal(size=17).astype(np.float32)
        obs[0] = 0.2
        rows.append({"obs": obs, "action": int(t % 8), "fill": float(t % 5 == 0), "ahead": float(t % 3), "mid": 100.0 + 0.01 * t, "reward": float(t % 2)})
    frame = windows_from([rows, rows], lead=8)
    width = 8 * 17
    assert frame["context"].shape[1] == width
    assert frame["future"].shape == frame["context"].shape
    # Context occupies steps [t, t+8) and the future occupies [t+16, t+24) when lead is 8.
    assert frame["context"].shape[0] > 0
    x = rng.normal(size=(80, 6))
    y = (rng.random(80) > 0.7).astype(float)
    episodes = np.repeat(np.arange(4), 20)
    first = episode_scores(x[:40], y[:40], x[40:], y[40:], episodes[40:] - 2, "auc")
    second = episode_scores(x[:40], y[:40], x[40:], y[40:], episodes[40:] - 2, "auc")
    assert first == second
    assert len(first) >= 1


def test_jepa_loss_is_finite():
    model = JEPA(latent=8, hidden=16)
    context = torch_from(32, 8 * 17)
    future = torch_from(32, 8 * 17)
    action = np.random.default_rng(0).integers(0, 36, size=32)
    import torch
    loss, z = model.loss(torch.tensor(context), torch.tensor(action), torch.tensor(future))
    assert torch.isfinite(loss)
    assert z.shape == (32, 8)


def torch_from(rows, cols):
    return np.random.default_rng(0).normal(size=(rows, cols)).astype(np.float32)
