"""Historical replay. Agents are not inserted into the book, so they have no market impact."""

import numpy as np

from research import config as C
from research.book import Book
from research.data import iter_messages, map_kind
from research.env import Context
from research.features import N_ACTIONS, featurize, imbalance, quote_prices


def tick_of(price, origin):
    return int(price // C.LOBSTER_TICK) - int(origin)


class _Account:
    def __init__(self, name, agent):
        self.name = name
        self.agent = agent
        self.cash = 0.0
        self.inventory = 0
        self.filled = 0.0
        self.bid = None
        self.ask = None
        self.obs = np.zeros(17, dtype=np.float32)
        self.started = False
        self.sigma = 0.2
        self.sigma_samples = []
        self.prev_mid = None
        self.wealth_start = None
        self.interval_start = None
        self.type_counts = np.zeros(6, dtype=np.float64)
        self.wealth_steps = []
        self.rewards = []
        self.inv_trace = []
        self.decisions = 0

    def summary(self, last_mid):
        pnls = np.asarray(self.wealth_steps, dtype=np.float64)
        std = float(pnls.std()) if pnls.size else 0.0
        return {
            "wealth": None if last_mid is None or not self.wealth_steps else float(self.cash + self.inventory * last_mid),
            "return": float(np.sum(self.rewards)) if self.rewards else None,
            "sharpe": None if std < 1e-8 else float(pnls.mean() / std),
            "filled": float(self.filled),
            "fill_rate": float(self.filled / max(self.decisions, 1)),
            "mean_abs_inv": float(np.mean(np.abs(self.inv_trace))) if self.inv_trace else 0.0,
            "end_inv": int(self.inv_trace[-1]) if self.inv_trace else 0,
            "decisions": self.decisions,
        }


def _volume_at(book, price, is_buy):
    bids, asks = book.depth(12)
    for level, volume in (bids if is_buy else asks):
        if level == price:
            return int(volume)
    return 0


def _offsets(action):
    if isinstance(action, tuple):
        return action
    n = len(C.OFFSETS)
    return C.OFFSETS[int(action) // n], C.OFFSETS[int(action) % n]


def run_panel(agents, act_t0, act_t1, origin, levels, decision=1.0):
    """One shared historical book, independent shadow accounts for each agent."""
    queue = 4096 if levels <= 2500 else 2048
    book = Book(levels, queue, 262144, 800000, strict=True)
    accounts = [_Account(name, agent) for name, agent in agents.items()]
    ids = {}
    next_id = 1
    last_mid = None
    compared = 0
    matched = 0
    skipped = 0
    applied = 0
    next_decision = act_t0

    def intern(external):
        nonlocal next_id
        if external not in ids:
            if next_id > 800000:
                raise RuntimeError("replay order ids exhausted")
            ids[external] = next_id
            next_id += 1
        return ids[external]

    def mid_now():
        _bid, _ask, _spread, mid = book.touch()
        return mid if mid is not None else last_mid

    def decide(now, mid):
        bids, asks = book.depth(5)
        spread = asks[0][0] - bids[0][0] if bids and asks else None
        micro_gap = 0.0
        if bids and asks:
            denom = bids[0][1] + asks[0][1]
            micro = (asks[0][0] * bids[0][1] + bids[0][0] * asks[0][1]) / denom if denom else mid
            micro_gap = micro - mid
        for account in accounts:
            dmid = 0.0 if account.prev_mid is None else mid - account.prev_mid
            if account.wealth_start is not None:
                wealth = account.cash + account.inventory * mid
                pnl = wealth - account.wealth_start
                dt = max(now - account.interval_start, 1e-6)
                account.rewards.append(pnl - C.PHI * abs(account.inventory) * dt)
                account.wealth_steps.append(pnl)
                account.inv_trace.append(account.inventory)
                if account.prev_mid is not None:
                    account.sigma_samples.append((mid - account.prev_mid) ** 2 / dt)
                    if len(account.sigma_samples) >= 3:
                        account.sigma = float(np.sqrt(np.mean(account.sigma_samples[-20:]))) + 1e-3
            account.prev_mid = mid
            ahead_bid = 0 if account.bid is None or not account.bid["live"] else account.bid["ahead"]
            ahead_ask = 0 if account.ask is None or not account.ask["live"] else account.ask["ahead"]
            bid_off = None if account.bid is None else account.bid["offset"]
            ask_off = None if account.ask is None else account.ask["offset"]
            account.obs = featurize(
                spread, imbalance(bids, asks, 1), imbalance(bids, asks, 5), account.inventory,
                micro_gap, bid_off, ask_off, ahead_bid, ahead_ask, dmid, account.sigma, account.type_counts,
            )
            if not account.started:
                account.agent.reset(account.obs)
                account.started = True
            ctx = Context(
                obs=account.obs, inventory=account.inventory, sigma=account.sigma,
                tau=max(act_t1 - now, decision), best_bid=book.best_bid(), best_ask=book.best_ask(),
                mid=mid, spread=0 if spread is None else int(spread),
            )
            bid_off, ask_off = _offsets(account.agent.act(ctx))
            if account.inventory >= C.INV_LIMIT:
                bid_off = None
            if account.inventory <= -C.INV_LIMIT:
                ask_off = None
            bid_px, ask_px = quote_prices(book.best_bid(), book.best_ask(), bid_off, ask_off)

            def shadow(price, is_buy, offset):
                if price is None:
                    return None
                return {"price": int(price), "ahead": _volume_at(book, int(price), is_buy), "live": True, "offset": offset}

            account.bid = shadow(bid_px, True, bid_off)
            account.ask = shadow(ask_px, False, ask_off)
            account.wealth_start = account.cash + account.inventory * mid
            account.interval_start = now
            account.type_counts[:] = 0
            account.decisions += 1

    def hit(account, quote, event_size, kind, level_before, price, is_bid):
        if quote is None or not quote["live"] or quote["price"] != price:
            return
        if kind in (4, 5):
            spill = event_size - quote["ahead"]
            quote["ahead"] = max(0.0, quote["ahead"] - event_size)
            if spill > 0:
                volume = min(float(C.QUOTE_SIZE), float(spill))
                if is_bid:
                    account.cash -= price * volume
                    account.inventory += volume
                else:
                    account.cash += price * volume
                    account.inventory -= volume
                account.filled += volume
                quote["live"] = False
        elif kind in (2, 3) and level_before > 0 and quote["ahead"] > 0:
            quote["ahead"] = max(0.0, quote["ahead"] - event_size * quote["ahead"] / level_before)

    for event in iter_messages(34200.0, act_t1):
        now = event["time"]
        if now >= act_t0 and now >= next_decision:
            mark = mid_now()
            if mark is not None:
                decide(now, mark)
                last_mid = mark
                next_decision += decision
        kind = event["type"]
        if kind == 7 or event["price"] <= 0:
            skipped += 1
            continue
        price = tick_of(event["price"], origin)
        if price <= 0 or price >= levels - 1:
            skipped += 1
            continue
        is_buy = event["direction"] > 0
        level_before = _volume_at(book, price, is_buy) if now >= act_t0 else 0
        order_id = intern(event["order_id"])
        if kind == 1:
            book.add_limit(order_id, price, max(event["size"], 1), is_buy)
        elif kind in (2, 4, 5) and book.live(order_id):
            state = book.queue(order_id)
            reduced = state["volume"] - event["size"]
            if reduced <= 0:
                book.cancel(order_id)
            else:
                book.reduce(order_id, reduced)
        elif kind == 3 and book.live(order_id):
            book.cancel(order_id)
        book.drain()
        if now >= act_t0:
            mapped = map_kind(kind, event["direction"])
            for account in accounts:
                if mapped >= 0:
                    account.type_counts[mapped] += 1
                if is_buy:
                    hit(account, account.bid, event["size"], kind, level_before, price, True)
                else:
                    hit(account, account.ask, event["size"], kind, level_before, price, False)
        if event["bid"] is not None and applied % 40 == 0:
            compared += 1
            if book.best_bid() == tick_of(event["bid"], origin) and book.best_ask() == tick_of(event["ask"], origin):
                matched += 1
        applied += 1
        _bid, _ask, _spread, mid = book.touch()
        if mid is not None:
            last_mid = mid
    if last_mid is not None:
        for account in accounts:
            if account.interval_start is not None:
                wealth = account.cash + account.inventory * last_mid
                pnl = wealth - account.wealth_start
                dt = max(act_t1 - account.interval_start, 1e-6)
                account.rewards.append(pnl - C.PHI * abs(account.inventory) * dt)
                account.wealth_steps.append(pnl)
                account.inv_trace.append(account.inventory)
    return {
        "accounts": {account.name: account.summary(last_mid) for account in accounts},
        "applied": applied,
        "skipped": skipped,
        "touch_checks": compared,
        "touch_matches": matched,
        "capacity_rejects": book.capacity_rejects(),
        "levels": levels,
        "origin": int(origin),
    }
