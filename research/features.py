"""Decision features shared by the simulator and the replay."""

import numpy as np

from research import config as C

OBS_DIM = 17
N_ACTIONS = len(C.OFFSETS) * len(C.OFFSETS)


def decode_action(action):
    n = len(C.OFFSETS)
    return C.OFFSETS[int(action) // n], C.OFFSETS[int(action) % n]


def join_action():
    n = len(C.OFFSETS)
    index = C.OFFSETS.index(0)
    return index * n + index


def quote_prices(best_bid, best_ask, bid_offset, ask_offset):
    """Negative offsets price inside the spread. Orders that would cross are pulled back one tick."""
    bid = None if bid_offset is None or best_bid is None else int(best_bid) - int(bid_offset)
    ask = None if ask_offset is None or best_ask is None else int(best_ask) + int(ask_offset)
    if bid is not None and best_ask is not None and bid >= best_ask:
        bid = int(best_ask) - 1
    if ask is not None and best_bid is not None and ask <= best_bid:
        ask = int(best_bid) + 1
    if bid is not None and ask is not None and bid >= ask:
        return None, None
    if bid is not None and bid <= 0:
        bid = None
    return bid, ask


def imbalance(levels_bid, levels_ask, n):
    bid = sum(v for _p, v in levels_bid[:n])
    ask = sum(v for _p, v in levels_ask[:n])
    total = bid + ask
    if total <= 0:
        return 0.0
    return (bid - ask) / total


def featurize(spread, imb1, imb5, inventory, micro_gap, bid_offset, ask_offset, ahead_bid, ahead_ask, mid_return, sigma, type_counts):
    obs = np.zeros(OBS_DIM, dtype=np.float32)
    obs[0] = 0.0 if spread is None else float(spread) / 10.0
    obs[1] = float(imb1)
    obs[2] = float(imb5)
    obs[3] = float(inventory) / float(C.INV_LIMIT)
    obs[4] = float(micro_gap) / 5.0
    obs[5] = -1.0 if bid_offset is None else float(bid_offset) / 8.0
    obs[6] = -1.0 if ask_offset is None else float(ask_offset) / 8.0
    obs[7] = float(ahead_bid) / 20.0
    obs[8] = float(ahead_ask) / 20.0
    obs[9] = float(mid_return) / 2.0
    obs[10] = float(sigma)
    counts = np.asarray(type_counts, dtype=np.float32)
    obs[11:17] = counts[:6] / 10.0
    return obs
