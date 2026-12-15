"""Exponential Hawkes generator and a state-aware order feeder."""

import numpy as np

from research import config as C
from research.book import Book


N_TYPES = 6
LIMIT_BID, LIMIT_ASK, CANCEL_BID, CANCEL_ASK, MARKET_BUY, MARKET_SELL = range(N_TYPES)


def branching_ratio(alpha, beta):
    g = np.asarray(alpha, dtype=np.float64) / np.maximum(np.asarray(beta, dtype=np.float64), 1e-12)
    return float(np.max(np.abs(np.linalg.eigvals(g))))


def stationary_rates(mu, alpha, beta):
    g = np.asarray(alpha, dtype=np.float64) / np.maximum(np.asarray(beta, dtype=np.float64), 1e-12)
    eye = np.eye(g.shape[0])
    return np.linalg.solve(eye - g, np.asarray(mu, dtype=np.float64))


class ExpHawkes:
    """Ogata thinning with recursive exponential excitation.

    S[i, j] sums decayed jumps of type j that excite type i.
    Intensity i is mu[i] + sum_j alpha[i, j] * S[i, j].
    """

    def __init__(self, mu, alpha, beta):
        self.mu = np.ascontiguousarray(mu, dtype=np.float64)
        self.alpha = np.ascontiguousarray(alpha, dtype=np.float64)
        self.beta = np.ascontiguousarray(beta, dtype=np.float64)
        self.d = int(self.mu.shape[0])
        self.S = np.zeros((self.d, self.d), dtype=np.float64)
        rho = branching_ratio(self.alpha, self.beta)
        if not np.isfinite(rho) or rho >= 1.0 - 1e-8:
            raise ValueError(f"Hawkes kernel is not stationary (branching ratio {rho})")
        self.rho = rho

    def reset(self):
        self.S[:] = 0.0

    def clone(self):
        return ExpHawkes(self.mu, self.alpha, self.beta)

    def intensity(self):
        return self.mu + np.sum(self.alpha * self.S, axis=1)

    def sample_gated(self, rng, gate):
        """Ogata step with a positive state multiplier that is constant between events."""
        gate = np.maximum(np.asarray(gate, dtype=np.float64), 1e-6)
        elapsed = 0.0
        rejects = 0
        while True:
            lam = np.maximum(self.intensity(), 0.0) * gate
            scale = float(lam.sum())
            dt = float(rng.exponential(1.0 / scale))
            elapsed += dt
            self.S *= np.exp(-self.beta * dt)
            lam2 = np.maximum(self.intensity(), 0.0) * gate
            scale2 = float(lam2.sum())
            if float(rng.random()) * scale <= scale2:
                kind = int(rng.choice(self.d, p=lam2 / scale2))
                self.S[:, kind] += 1.0
                return elapsed, kind
            rejects += 1
            if rejects > 10000:
                raise RuntimeError("Ogata thinning did not accept an event")

    def sample(self, rng):
        # Rejected proposals still consume time. Return the full wait.
        elapsed = 0.0
        rejects = 0
        while True:
            lam = np.maximum(self.intensity(), 0.0)
            scale = float(lam.sum())
            dt = float(rng.exponential(1.0 / scale))
            elapsed += dt
            self.S *= np.exp(-self.beta * dt)
            lam2 = np.maximum(self.intensity(), 0.0)
            scale2 = float(lam2.sum())
            if float(rng.random()) * scale <= max(scale2, 0.0):
                probs = lam2 / scale2
                kind = int(rng.choice(self.d, p=probs))
                self.S[:, kind] += 1.0
                return elapsed, kind
            rejects += 1
            if rejects > 10000:
                raise RuntimeError("Ogata thinning did not accept an event")


class Marks:
    def __init__(self, limit_depth, cancel_depth, sizes):
        self.limit_depth = [np.asarray(x, dtype=np.int32) for x in limit_depth]
        self.cancel_depth = [np.asarray(x, dtype=np.int32) for x in cancel_depth]
        self.sizes = np.asarray(sizes, dtype=np.int32)
        if self.sizes.size == 0:
            self.sizes = np.array([1], dtype=np.int32)

    def _pick(self, rng, values):
        return int(values[int(rng.integers(values.size))])

    def limit_distance(self, rng, is_buy):
        return self._pick(rng, self.limit_depth[0 if is_buy else 1])

    def cancel_distance(self, rng, is_buy):
        return self._pick(rng, self.cancel_depth[0 if is_buy else 1])

    def size(self, rng):
        return max(1, self._pick(rng, self.sizes))


def default_marks():
    limit = np.array([-1, 0, 0, 0, 1, 1, 2, 3, 5], dtype=np.int32)
    cancel = np.array([0, 0, 0, 1, 2, 4], dtype=np.int32)
    sizes = np.array([1, 1, 1, 2, 5], dtype=np.int32)
    return Marks([limit, limit.copy()], [cancel, cancel.copy()], sizes)


class _Side:
    def __init__(self):
        self.ids = []
        self.pos = {}
        self.price = {}
        self.by_price = {}

    def __len__(self):
        return len(self.ids)

    def add(self, order_id, price):
        if order_id in self.pos:
            return
        self.pos[order_id] = len(self.ids)
        self.ids.append(order_id)
        self.price[order_id] = int(price)
        bucket = self.by_price.get(int(price))
        if bucket is None:
            bucket = []
            self.by_price[int(price)] = bucket
        bucket.append(order_id)

    def discard(self, order_id):
        index = self.pos.pop(order_id, None)
        if index is None:
            return
        price = self.price.pop(order_id)
        bucket = self.by_price.get(price)
        if bucket is not None:
            try:
                bucket.remove(order_id)
            except ValueError:
                pass
            if not bucket:
                self.by_price.pop(price, None)
        last = self.ids[-1]
        if last != order_id:
            self.ids[index] = last
            self.pos[last] = index
        self.ids.pop()

    def choice(self, rng):
        return self.ids[int(rng.integers(len(self.ids)))]

    def at_price(self, price):
        return self.by_price.get(int(price), ())


class Flow:
    """Hawkes event times. Marks are applied to a live Raijin book.

    Cancels name a resting order. Marketable orders match. Empty sides are
    replenished at the last exogenous touch so a far quote cannot become the
    reference price by emptying the book.
    """

    def __init__(self, book, kernel, marks, rng, anchor=C.SIM_ANCHOR, state_dependent=False, gate_params=None):
        self.book = book
        self.kernel = kernel
        self.marks = marks
        self.rng = rng
        self.anchor = int(anchor)
        self.state_dependent = bool(state_dependent)
        self.gate_params = gate_params or {
            "n_ref": 8.0,
            "spread_ref": 10.0,
            "cancel_power": 0.4,
            "limit_power": 0.4,
            "market_power": 0.3,
            "spread_power": 0.3,
        }
        self.t = 0.0
        self.next_id = 1
        self.bids = _Side()
        self.asks = _Side()
        self.agent_ids = set()
        self.last_bid = self.anchor - 1
        self.last_ask = self.anchor
        self.out_of_range = 0
        self.rejected_cancels = 0
        self.replenish = 0
        self.spread_repairs = 0
        self.max_spread = 30
        self.events = 0
        self._seed()

    def alloc(self):
        order_id = self.next_id
        self.next_id += 1
        if order_id > C.SIM_MAX_ID:
            raise RuntimeError("order id space exhausted")
        return order_id

    def _side(self, is_buy):
        return self.bids if is_buy else self.asks

    def track(self, order_id, is_buy, price, agent=False):
        self._side(is_buy).add(order_id, price)
        if agent:
            self.agent_ids.add(order_id)

    def forget(self, order_id):
        self.bids.discard(order_id)
        self.asks.discard(order_id)
        self.agent_ids.discard(order_id)

    def exogenous_best(self, is_buy):
        side = self.bids if is_buy else self.asks
        best = None
        for price, bucket in side.by_price.items():
            if not any(order_id not in self.agent_ids for order_id in bucket):
                continue
            if best is None or (price > best if is_buy else price < best):
                best = price
        return best

    def _consume(self, receipts):
        for maker, _taker, _price, _volume in receipts:
            if not self.book.live(maker):
                self.forget(maker)
        return receipts

    def _post_limit(self, is_buy, price, volume):
        price = int(price)
        if price <= 0 or price >= self.book.levels - 1:
            self.out_of_range += 1
            return []
        order_id = self.alloc()
        self.book.add_limit(order_id, price, volume, is_buy)
        receipts = self.book.drain()
        if self.book.live(order_id):
            state = self.book.queue(order_id)
            self.track(order_id, is_buy, state["price"])
        return self._consume(receipts)

    def _seed(self):
        for depth in range(1, 5):
            self._post_limit(True, self.anchor - depth, 8)
            self._post_limit(False, self.anchor + depth - 1, 8)
        self.ensure_touch()

    def ensure_touch(self):
        bid = self.exogenous_best(True)
        ask = self.exogenous_best(False)
        if bid is not None:
            self.last_bid = bid
        if ask is not None:
            self.last_ask = ask
        if bid is None:
            price = self.last_bid
            if ask is not None and price >= ask:
                price = ask - 1
            self._post_limit(True, price, 5)
            self.replenish += 1
        if self.exogenous_best(False) is None:
            price = self.last_ask
            bid_now = self.exogenous_best(True)
            if bid_now is not None and price <= bid_now:
                price = bid_now + 1
            self._post_limit(False, price, 5)
            self.replenish += 1
        bid = self.exogenous_best(True)
        ask = self.exogenous_best(False)
        if bid is not None and ask is not None and ask - bid > self.max_spread:
            mid = int(round(0.5 * (bid + ask)))
            self._post_limit(True, mid - 1, 6)
            self._post_limit(False, mid + 1, 6)
            self.spread_repairs += 1

    def _cancel(self, is_buy):
        side = self._side(is_buy)
        if len(side) == 0:
            self.rejected_cancels += 1
            return []
        touch = self.book.best_bid() if is_buy else self.book.best_ask()
        chosen = None
        if touch is not None:
            distance = self.marks.cancel_distance(self.rng, is_buy)
            target = touch - distance if is_buy else touch + distance
            bucket = side.at_price(target)
            if bucket:
                chosen = bucket[int(self.rng.integers(len(bucket)))]
        if chosen is None:
            chosen = side.choice(self.rng)
        self.book.cancel(chosen)
        self.forget(chosen)
        return []

    def _market(self, is_buy):
        # Touch-only IOC. A sweeping market would trade through empty ticks and
        # pick off a quote sitting far from the exogenous touch.
        touch = self.exogenous_best(not is_buy)
        if touch is None:
            self.ensure_touch()
            touch = self.exogenous_best(not is_buy)
        if touch is None:
            return []
        order_id = self.alloc()
        self.book.add_ioc(order_id, touch, self.marks.size(self.rng), is_buy)
        return self._consume(self.book.drain())

    def _limit(self, is_buy):
        touch = self.book.best_bid() if is_buy else self.book.best_ask()
        if touch is None:
            touch = self.last_bid if is_buy else self.last_ask
        distance = self.marks.limit_distance(self.rng, is_buy)
        price = touch - distance if is_buy else touch + distance
        other = self.book.best_ask() if is_buy else self.book.best_bid()
        if other is not None:
            if is_buy and price >= other:
                price = other - 1
            if (not is_buy) and price <= other:
                price = other + 1
        return self._post_limit(is_buy, price, self.marks.size(self.rng))

    def gate(self):
        if not self.state_dependent:
            return np.ones(self.kernel.d, dtype=np.float64)
        params = self.gate_params
        n_bid = max(len(self.bids), 1)
        n_ask = max(len(self.asks), 1)
        _bid, _ask, spread, _mid = self.book.touch()
        spread = 1.0 if spread is None else max(float(spread), 1.0)
        n_ref = max(float(params["n_ref"]), 1.0)
        spread_ref = max(float(params["spread_ref"]), 1.0)
        gate = np.ones(self.kernel.d, dtype=np.float64)
        gate[CANCEL_BID] = (n_bid / n_ref) ** float(params["cancel_power"])
        gate[CANCEL_ASK] = (n_ask / n_ref) ** float(params["cancel_power"])
        gate[LIMIT_BID] = (n_ref / n_bid) ** float(params["limit_power"]) * (spread / spread_ref) ** float(params["spread_power"])
        gate[LIMIT_ASK] = (n_ref / n_ask) ** float(params["limit_power"]) * (spread / spread_ref) ** float(params["spread_power"])
        gate[MARKET_BUY] = (n_ref / n_ask) ** float(params["market_power"])
        gate[MARKET_SELL] = (n_ref / n_bid) ** float(params["market_power"])
        return np.clip(gate, 0.3, 3.0)

    def next_event(self):
        if self.state_dependent:
            dt, kind = self.kernel.sample_gated(self.rng, self.gate())
        else:
            dt, kind = self.kernel.sample(self.rng)
        self.t += dt
        if kind == LIMIT_BID:
            receipts = self._limit(True)
        elif kind == LIMIT_ASK:
            receipts = self._limit(False)
        elif kind == CANCEL_BID:
            receipts = self._cancel(True)
        elif kind == CANCEL_ASK:
            receipts = self._cancel(False)
        elif kind == MARKET_BUY:
            receipts = self._market(True)
        else:
            receipts = self._market(False)
        self.ensure_touch()
        self.events += 1
        return kind, dt, receipts


def poisson_kernel(hawkes):
    rates = stationary_rates(hawkes.mu, hawkes.alpha, hawkes.beta)
    zero = np.zeros_like(hawkes.alpha)
    beta = np.ones_like(hawkes.beta)
    return ExpHawkes(rates, zero, beta)


def make_kernel(mu, alpha, beta):
    return ExpHawkes(mu, alpha, beta)


def demo_kernel(scale=1.0):
    """A stationary 6-type kernel used when real parameters are not loaded."""
    mu = np.array([2.0, 2.0, 1.6, 1.6, 0.7, 0.7]) * scale
    alpha = np.zeros((N_TYPES, N_TYPES))
    for i in range(N_TYPES):
        alpha[i, i] = 0.8 * scale
    alpha[MARKET_BUY, LIMIT_ASK] = 0.3
    alpha[MARKET_SELL, LIMIT_BID] = 0.3
    alpha[CANCEL_BID, LIMIT_BID] = 0.4
    alpha[CANCEL_ASK, LIMIT_ASK] = 0.4
    beta = np.full((N_TYPES, N_TYPES), 4.0)
    return ExpHawkes(mu, alpha, beta)
