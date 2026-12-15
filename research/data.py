"""LOBSTER sample loader. Rows outside the requested clock window are skipped."""

from pathlib import Path

import numpy as np

from research import config as C

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "lobster" / C.LOBSTER_SUBDIRS[0]


def message_path():
    return DATA / C.MESSAGE_NAME


def orderbook_path():
    return DATA / C.ORDERBOOK_NAME


def ensure_lobster():
    """Download the public AAPL sample when the files are not already on disk."""
    if message_path().exists() and orderbook_path().exists():
        return message_path(), orderbook_path()
    from huggingface_hub import hf_hub_download

    DATA.mkdir(parents=True, exist_ok=True)
    names = (C.MESSAGE_NAME, C.ORDERBOOK_NAME)
    for name in names:
        last_error = None
        for sub in C.LOBSTER_SUBDIRS:
            try:
                hf_hub_download(
                    repo_id=C.LOBSTER_REPO,
                    repo_type="dataset",
                    filename=f"{sub}/{name}",
                    local_dir=str(DATA.parent),
                )
                last_error = None
                break
            except Exception as exc:
                last_error = exc
        if last_error is not None and not (DATA / name).exists():
            # hf_hub_download keeps the remote subdirectory. Accept either layout.
            found = list(DATA.parent.rglob(name))
            if not found:
                raise FileNotFoundError(
                    f"Could not download {name} from {C.LOBSTER_REPO}. Last error: {last_error}"
                )
    # Flatten whichever subdirectory the hub used into data/lobster/<expected subdir>/.
    for name in names:
        dest = DATA / name
        if dest.exists():
            continue
        matches = list((DATA.parent).rglob(name))
        if not matches:
            raise FileNotFoundError(name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        matches[0].replace(dest)
    return message_path(), orderbook_path()


def map_kind(event_type, direction):
    buy = direction > 0
    if event_type == 1:
        return 0 if buy else 1
    if event_type in (2, 3):
        return 2 if buy else 3
    if event_type in (4, 5):
        # An execution of a resting buy is an aggressive sell, and the reverse.
        return 5 if buy else 4
    return -1


def _touch(line):
    parts = line.split(",")
    ask_px, ask_sz, bid_px, bid_sz = (int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3]))
    if ask_sz <= 0 or bid_sz <= 0:
        return None, None
    return bid_px, ask_px


def collapse_bursts(times, types, min_dt=C.MIN_EVENT_DT):
    """Drop events closer than min_dt to the previous kept event.

    LOBSTER prints many messages with identical or sub-millisecond stamps
    (split executions, cancel-replace pairs). Fitting those gaps drives the
    exponential decay to a few milliseconds. The likelihood below is for the
    process of events separated by at least min_dt.
    """
    times = np.asarray(times, dtype=np.float64)
    types = np.asarray(types, dtype=np.int64)
    if times.size == 0:
        return times, types
    keep = np.zeros(times.size, dtype=bool)
    keep[0] = True
    last = times[0]
    for i in range(1, times.size):
        if times[i] - last >= min_dt:
            keep[i] = True
            last = times[i]
    return times[keep], types[keep]


def load_gate_sample(t0, t1):
    """Event type with the touch size and spread just before the event."""
    ensure_lobster()
    kinds, bid_sz, ask_sz, spreads = [], [], [], []
    with message_path().open() as messages, orderbook_path().open() as books:
        previous = None
        for mline, oline in zip(messages, books):
            stamp = float(mline.split(",", 1)[0])
            if stamp < t0:
                previous = oline
                continue
            if stamp >= t1:
                break
            parts = mline.rstrip("\n").split(",")
            kind = map_kind(int(parts[1]), int(parts[5]))
            if kind >= 0 and previous is not None:
                top = previous.split(",")
                ask_px, ask_s, bid_px, bid_s = int(top[0]), int(top[1]), int(top[2]), int(top[3])
                if ask_s > 0 and bid_s > 0 and ask_px > bid_px:
                    kinds.append(kind)
                    bid_sz.append(bid_s)
                    ask_sz.append(ask_s)
                    spreads.append((ask_px - bid_px) / C.LOBSTER_TICK)
            previous = oline
    return (
        np.asarray(kinds, dtype=np.int64),
        np.asarray(bid_sz, dtype=np.float64),
        np.asarray(ask_sz, dtype=np.float64),
        np.asarray(spreads, dtype=np.float64),
    )


def load_window(t0, t1):
    ensure_lobster()
    times, kinds, sizes, prices, directions = [], [], [], [], []
    pre_bid, pre_ask = [], []
    with message_path().open() as messages, orderbook_path().open() as books:
        previous = None
        for mline, oline in zip(messages, books):
            stamp = float(mline.split(",", 1)[0])
            if stamp < t0:
                previous = oline
                continue
            if stamp >= t1:
                break
            parts = mline.rstrip("\n").split(",")
            kind = map_kind(int(parts[1]), int(parts[5]))
            bid, ask = (None, None) if previous is None else _touch(previous)
            if kind >= 0:
                times.append(stamp)
                kinds.append(kind)
                sizes.append(int(parts[3]))
                prices.append(int(parts[4]))
                directions.append(int(parts[5]))
                pre_bid.append(-1 if bid is None else bid)
                pre_ask.append(-1 if ask is None else ask)
            previous = oline
    return {
        "time": np.asarray(times, dtype=np.float64),
        "kind": np.asarray(kinds, dtype=np.int64),
        "size": np.asarray(sizes, dtype=np.int32),
        "price": np.asarray(prices, dtype=np.int64),
        "direction": np.asarray(directions, dtype=np.int8),
        "pre_bid": np.asarray(pre_bid, dtype=np.int64),
        "pre_ask": np.asarray(pre_ask, dtype=np.int64),
        "t0": float(t0),
        "t1": float(t1),
    }


def book_path(t0, t1, stride=1):
    times, spreads, mids = [], [], []
    with message_path().open() as messages, orderbook_path().open() as books:
        index = 0
        for mline, oline in zip(messages, books):
            stamp = float(mline.split(",", 1)[0])
            if stamp < t0:
                continue
            if stamp >= t1:
                break
            if index % stride == 0:
                bid, ask = _touch(oline)
                if bid is not None:
                    spread = (ask - bid) / C.LOBSTER_TICK
                    mid = (ask + bid) / (2.0 * C.LOBSTER_TICK)
                    times.append(stamp - t0)
                    spreads.append(spread)
                    mids.append(mid)
            index += 1
    return (
        np.asarray(times, dtype=np.float64),
        np.asarray(spreads, dtype=np.float64),
        np.asarray(mids, dtype=np.float64),
    )


def iter_messages(t0, t1):
    ensure_lobster()
    with message_path().open() as messages, orderbook_path().open() as books:
        for mline, oline in zip(messages, books):
            parts = mline.rstrip("\n").split(",")
            stamp = float(parts[0])
            if stamp < t0:
                continue
            if stamp >= t1:
                break
            bid, ask = _touch(oline)
            yield {
                "time": stamp,
                "type": int(parts[1]),
                "order_id": int(parts[2]),
                "size": int(parts[3]),
                "price": int(parts[4]),
                "direction": int(parts[5]),
                "bid": bid,
                "ask": ask,
            }


def price_span(windows):
    low, high = None, None
    count = 0
    for t0, t1 in windows:
        for event in iter_messages(t0, t1):
            if event["type"] == 7 or event["price"] <= 0:
                continue
            price = event["price"]
            low = price if low is None else min(low, price)
            high = price if high is None else max(high, price)
            count += 1
    return low, high, count


def depth_histogram(window, limit=20000):
    """Empirical distances from the touch, in cents, clipped to [-2, 15]."""
    limit_depths = [[], []]
    cancel_depths = [[], []]
    sizes = []
    for kind, price, size, pre_bid, pre_ask in zip(window["kind"], window["price"], window["size"], window["pre_bid"], window["pre_ask"]):
        if size > 0 and len(sizes) < limit:
            sizes.append(int(min(size, 500)))
        if pre_bid < 0 or pre_ask < 0:
            continue
        if kind == 0:
            depth = int(np.clip((pre_bid - price) // C.LOBSTER_TICK, -2, 15))
            if len(limit_depths[0]) < limit:
                limit_depths[0].append(depth)
        elif kind == 1:
            depth = int(np.clip((price - pre_ask) // C.LOBSTER_TICK, -2, 15))
            if len(limit_depths[1]) < limit:
                limit_depths[1].append(depth)
        elif kind == 2:
            depth = int(np.clip((pre_bid - price) // C.LOBSTER_TICK, 0, 15))
            if len(cancel_depths[0]) < limit:
                cancel_depths[0].append(depth)
        elif kind == 3:
            depth = int(np.clip((price - pre_ask) // C.LOBSTER_TICK, 0, 15))
            if len(cancel_depths[1]) < limit:
                cancel_depths[1].append(depth)
    return limit_depths, cancel_depths, sizes
