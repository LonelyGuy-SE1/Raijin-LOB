"""Scripted market-making policies. Offsets are ticks behind the touch."""

import numpy as np

from research import config as C


class Scripted:
    def __init__(self, fn, name):
        self.fn = fn
        self.name = name

    def reset(self, obs):
        return None

    def act(self, ctx):
        return self.fn(ctx)


def hold(_ctx):
    return (None, None)


def join_touch(_ctx):
    return (0, 0)


def fixed_spread(_ctx):
    return (1, 1)


def avellaneda_stoikov(gamma, k):
    def act(ctx):
        variance = ctx.sigma * ctx.sigma
        shift = -ctx.inventory * gamma * variance * ctx.tau
        half = 0.5 * gamma * variance * ctx.tau + (1.0 / gamma) * np.log(1.0 + gamma / k)
        if ctx.best_bid is None or ctx.best_ask is None or ctx.mid is None:
            return (None, None)
        bid_px = ctx.mid + shift - half
        ask_px = ctx.mid + shift + half
        bid_off = int(np.clip(np.rint(ctx.best_bid - bid_px), -2, 20))
        ask_off = int(np.clip(np.rint(ask_px - ctx.best_ask), -2, 20))
        if ctx.inventory >= C.INV_LIMIT:
            bid_off = None
        if ctx.inventory <= -C.INV_LIMIT:
            ask_off = None
        return (bid_off, ask_off)

    return act


def linear_inventory(base, kappa):
    def act(ctx):
        bid_off = int(np.clip(np.rint(base + kappa * ctx.inventory), 0, 8))
        ask_off = int(np.clip(np.rint(base - kappa * ctx.inventory), 0, 8))
        if ctx.inventory >= C.INV_LIMIT:
            bid_off = None
        if ctx.inventory <= -C.INV_LIMIT:
            ask_off = None
        return (bid_off, ask_off)

    return act


def as_grid():
    return [(g, k) for g in C.AS_GAMMA for k in C.AS_K]


def lin_grid():
    return [(b, k) for b in C.LIN_BASE for k in C.LIN_KAPPA]
