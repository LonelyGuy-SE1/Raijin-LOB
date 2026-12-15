"""Thin wrapper around the Raijin pybind module."""

import raijin_core

from research import config as C

LIMIT = 0
MARKET = 1
GTC = 0
IOC = 1


class Book:
    def __init__(self, levels, queue, pool, max_id, strict=True):
        self.levels = int(levels)
        self._b = raijin_core.Book(int(pool), int(levels), int(queue), int(max_id))
        self._b.set_strict_capacity(bool(strict))

    @classmethod
    def sim(cls, strict=True):
        return cls(C.SIM_LEVELS, C.SIM_QUEUE, C.SIM_POOL, C.SIM_MAX_ID, strict=strict)

    def add_limit(self, order_id, price, volume, is_buy):
        return self._b.add(int(order_id), int(price), int(volume), bool(is_buy), LIMIT, GTC)

    def add_market(self, order_id, volume, is_buy):
        return self._b.add(int(order_id), 0, int(volume), bool(is_buy), MARKET, IOC)

    def add_ioc(self, order_id, price, volume, is_buy):
        return self._b.add(int(order_id), int(price), int(volume), bool(is_buy), LIMIT, IOC)

    def cancel(self, order_id):
        return bool(self._b.cancel(int(order_id)))

    def reduce(self, order_id, new_volume):
        return bool(self._b.reduce(int(order_id), int(new_volume)))

    def live(self, order_id):
        return bool(self._b.live(int(order_id)))

    def best_bid(self):
        return self._b.best_bid()

    def best_ask(self):
        return self._b.best_ask()

    def queue(self, order_id):
        live, is_buy, price, volume, ahead, orders = self._b.queue(int(order_id))
        return {
            "live": bool(live),
            "is_buy": bool(is_buy),
            "price": int(price),
            "volume": int(volume),
            "volume_ahead": int(ahead),
            "orders_ahead": int(orders),
        }

    def depth(self, n):
        bids, asks = self._b.depth(int(n))
        return [(int(p), int(v)) for p, v in bids], [(int(p), int(v)) for p, v in asks]

    def drain(self):
        return [(int(a), int(b), int(c), int(d)) for a, b, c, d in self._b.drain()]

    def capacity_rejects(self):
        return int(self._b.capacity_reject_count())

    def touch(self):
        bid, ask = self.best_bid(), self.best_ask()
        if bid is None or ask is None:
            return bid, ask, None, None
        spread = int(ask) - int(bid)
        mid = 0.5 * (int(bid) + int(ask))
        return int(bid), int(ask), spread, mid
