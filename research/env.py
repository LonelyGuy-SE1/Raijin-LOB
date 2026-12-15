"""Gymnasium market-making environment on a Raijin book."""

import numpy as np
import gymnasium as gym
from gymnasium import spaces

from research import config as C
from research.book import Book
from research.features import OBS_DIM, N_ACTIONS, decode_action, featurize, imbalance, quote_prices
from research.flow import Flow, N_TYPES


class Context:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class MarketMakingEnv(gym.Env):
    """One decision replaces both quotes. Fills are Raijin executions.

    Reward is the change in cash plus inventory marked to the exogenous mid,
    minus phi * |inventory| * dt. The exogenous mid ignores the agent's own
    size, so a quote posted far from the touch does not set the mark.
    """

    metadata = {"render_modes": []}

    def __init__(self, kernel, marks, seed=0, fee=C.FEE, latency=C.LATENCY, phi=C.PHI, episode_steps=C.EPISODE_STEPS, events_per_step=C.EVENTS_PER_STEP, opponent="none", state_dependent=False, gate_params=None):
        self.kernel_template = kernel
        self.marks = marks
        self.fee = float(fee)
        self.latency = int(latency)
        self.phi = float(phi)
        self.episode_steps = int(episode_steps)
        self.events_per_step = int(events_per_step)
        self.opponent = opponent
        self.state_dependent = bool(state_dependent)
        self.gate_params = gate_params
        self.base_seed = int(seed)
        self.action_space = spaces.Discrete(N_ACTIONS)
        self.observation_space = spaces.Box(-np.inf, np.inf, shape=(OBS_DIM,), dtype=np.float32)
        self._rng = np.random.default_rng(self.base_seed)
        self.book = None
        self.flow = None

    def reset(self, *, seed=None, options=None):
        if seed is not None:
            self.base_seed = int(seed)
        else:
            self.base_seed += 1
        self._rng = np.random.default_rng(self.base_seed)
        self.book = Book.sim()
        self.flow = Flow(
            self.book, self.kernel_template.clone(), self.marks, self._rng,
            state_dependent=self.state_dependent, gate_params=self.gate_params,
        )
        self.opp_bid = None
        self.opp_ask = None
        for _ in range(C.BURN_IN):
            self.flow.next_event()
        self.step_i = 0
        self.cash = 0.0
        self.inventory = 0
        self.filled = 0.0
        self.bid_id = None
        self.ask_id = None
        self.bid_offset = None
        self.ask_offset = None
        self.pending = None
        self.type_counts = np.zeros(N_TYPES, dtype=np.float64)
        self.last_mid = self._reference_mid()
        self.prev_mid = self.last_mid
        self.sigma = 0.2
        self._sigma_samples = []
        self.wealth = self._wealth()
        self.rewards = []
        self.wealth_steps = []
        self.inv_trace = []
        self._step_dt = 0.5
        return self._obs(), self._info()

    def _reference_mid(self):
        bids, asks = self.book.depth(4)
        bids = self._strip(bids, self.bid_id)
        asks = self._strip(asks, self.ask_id)
        if not bids or not asks:
            return self.last_mid if self.last_mid is not None else float(C.SIM_ANCHOR)
        mid = 0.5 * (bids[0][0] + asks[0][0])
        self.last_mid = mid
        return mid

    def _strip(self, levels, order_id):
        if order_id is None or not self.book.live(order_id):
            return list(levels)
        state = self.book.queue(order_id)
        kept = []
        for price, volume in levels:
            if price == state["price"]:
                volume -= state["volume"]
            if volume > 0:
                kept.append((price, volume))
        return kept

    def _wealth(self):
        return self.cash + self.inventory * self._reference_mid()

    def _apply_receipts(self, receipts):
        for maker, taker, price, volume in receipts:
            self._apply_id(maker, price, volume)
            self._apply_id(taker, price, volume)

    def _apply_id(self, order_id, price, volume):
        if order_id == self.bid_id:
            self.cash -= price * volume
            self.cash -= self.fee * volume
            self.inventory += volume
            self.filled += volume
        elif order_id == self.ask_id:
            self.cash += price * volume
            self.cash -= self.fee * volume
            self.inventory -= volume
            self.filled += volume

    def _pull(self):
        for order_id in (self.bid_id, self.ask_id):
            if order_id is None:
                continue
            if self.book.live(order_id):
                self.book.cancel(order_id)
            self.flow.forget(order_id)
        self.bid_id = None
        self.ask_id = None

    def _keep_or_replace(self, current, is_buy, price, offset, size):
        if current is not None and self.book.live(current):
            state = self.book.queue(current)
            if state["price"] == int(price):
                return current, offset
            self.book.cancel(current)
            self.flow.forget(current)
        order_id = self.flow.alloc()
        self.book.add_limit(order_id, int(price), int(size), is_buy)
        self._apply_receipts(self.book.drain())
        if self.book.live(order_id):
            state = self.book.queue(order_id)
            self.flow.track(order_id, is_buy, state["price"], agent=True)
            return order_id, offset
        return None, None

    def _post(self, bid_offset, ask_offset):
        if self.inventory >= C.INV_LIMIT:
            bid_offset = None
        if self.inventory <= -C.INV_LIMIT:
            ask_offset = None
        best_bid, best_ask, _spread, _mid = self.book.touch()
        bid_px, ask_px = quote_prices(best_bid, best_ask, bid_offset, ask_offset)
        self.bid_offset = None
        self.ask_offset = None
        if bid_px is None:
            if self.bid_id is not None:
                if self.book.live(self.bid_id):
                    self.book.cancel(self.bid_id)
                self.flow.forget(self.bid_id)
                self.bid_id = None
        else:
            self.bid_id, self.bid_offset = self._keep_or_replace(self.bid_id, True, bid_px, bid_offset, C.QUOTE_SIZE)
        if ask_px is None:
            if self.ask_id is not None:
                if self.book.live(self.ask_id):
                    self.book.cancel(self.ask_id)
                self.flow.forget(self.ask_id)
                self.ask_id = None
        else:
            self.ask_id, self.ask_offset = self._keep_or_replace(self.ask_id, False, ask_px, ask_offset, C.QUOTE_SIZE)
        if self.book.capacity_rejects():
            raise RuntimeError("capacity reject while posting")

    def _refresh_opponent(self):
        if self.opponent == "none":
            return
        for order_id in (self.opp_bid, self.opp_ask):
            if order_id is not None and self.book.live(order_id):
                self.book.cancel(order_id)
                self.flow.forget(order_id)
        self.opp_bid = self.opp_ask = None
        best_bid, best_ask, _spread, _mid = self.book.touch()
        if self.opponent == "skew":
            bid_off, ask_off, size = 2, 2, 4
        else:
            bid_off, ask_off, size = 0, 0, 2
        bid_px, ask_px = quote_prices(best_bid, best_ask, bid_off, ask_off)
        if bid_px is not None:
            self.opp_bid = self.flow.alloc()
            self.book.add_limit(self.opp_bid, bid_px, size, True)
            self.book.drain()
            if self.book.live(self.opp_bid):
                self.flow.track(self.opp_bid, True, bid_px, agent=False)
            else:
                self.opp_bid = None
        if ask_px is not None:
            self.opp_ask = self.flow.alloc()
            self.book.add_limit(self.opp_ask, ask_px, size, False)
            self.book.drain()
            if self.book.live(self.opp_ask):
                self.flow.track(self.opp_ask, False, ask_px, agent=False)
            else:
                self.opp_ask = None

    def _offsets(self, action):
        if isinstance(action, tuple):
            return action
        return decode_action(action)

    def _ahead(self, order_id):
        if order_id is None or not self.book.live(order_id):
            return 0
        return self.book.queue(order_id)["volume_ahead"]

    def _obs(self):
        bids, asks = self.book.depth(5)
        bids = self._strip(bids, self.bid_id)
        asks = self._strip(asks, self.ask_id)
        spread = None
        micro_gap = 0.0
        if bids and asks:
            spread = asks[0][0] - bids[0][0]
            mid = 0.5 * (bids[0][0] + asks[0][0])
            denom = bids[0][1] + asks[0][1]
            micro = (asks[0][0] * bids[0][1] + bids[0][0] * asks[0][1]) / denom if denom else mid
            micro_gap = micro - mid
        mid_return = 0.0 if self.prev_mid is None else self._reference_mid() - self.prev_mid
        return featurize(
            spread,
            imbalance(bids, asks, 1),
            imbalance(bids, asks, 5),
            self.inventory,
            micro_gap,
            self.bid_offset,
            self.ask_offset,
            self._ahead(self.bid_id),
            self._ahead(self.ask_id),
            mid_return,
            self.sigma,
            self.type_counts,
        )

    def context(self):
        _bid, _ask, spread, mid = self.book.touch()
        remaining = max(self.episode_steps - self.step_i, 1)
        return Context(
            obs=self._obs(),
            inventory=self.inventory,
            sigma=self.sigma,
            tau=remaining * self._step_dt,
            best_bid=self.book.best_bid(),
            best_ask=self.book.best_ask(),
            mid=self._reference_mid(),
            spread=0 if spread is None else int(spread),
        )

    def step(self, action):
        self._refresh_opponent()
        start_t = self.flow.t
        start_wealth = self._wealth()
        self.prev_mid = self.last_mid
        if self.latency <= 0:
            bid_offset, ask_offset = self._offsets(action)
            self._post(bid_offset, ask_offset)
            self.pending = None
        else:
            self.pending = [self.latency, action]
        self.type_counts = np.zeros(N_TYPES, dtype=np.float64)
        for _ in range(self.events_per_step):
            if self.pending is not None:
                self.pending[0] -= 1
                if self.pending[0] <= 0:
                    bid_offset, ask_offset = self._offsets(self.pending[1])
                    self._post(bid_offset, ask_offset)
                    self.pending = None
            _kind, _dt, receipts = self.flow.next_event()
            self.type_counts[_kind] += 1
            self._apply_receipts(receipts)
        if self.book.capacity_rejects():
            raise RuntimeError("capacity reject during the episode")
        end_t = self.flow.t
        dt = max(end_t - start_t, 1e-6)
        self._step_dt = dt
        mid_now = self._reference_mid()
        if self.prev_mid is not None and dt > 0:
            delta = float(np.clip(mid_now - self.prev_mid, -5.0, 5.0))
            self._sigma_samples.append(delta ** 2 / dt)
            window = self._sigma_samples[-20:]
            if len(window) >= 3:
                self.sigma = float(np.sqrt(np.mean(window))) + 1e-3
        wealth = self._wealth()
        pnl = wealth - start_wealth
        reward = pnl - self.phi * abs(self.inventory) * dt
        self.wealth = wealth
        self.rewards.append(reward)
        self.wealth_steps.append(pnl)
        self.inv_trace.append(self.inventory)
        self.step_i += 1
        terminated = False
        truncated = self.step_i >= self.episode_steps
        return self._obs(), float(reward), terminated, truncated, self._info()

    def _info(self):
        return {
            "wealth": self.wealth,
            "inventory": self.inventory,
            "filled": self.filled,
            "cash": self.cash,
            "capacity_rejects": self.book.capacity_rejects() if self.book else 0,
            "replenish": self.flow.replenish if self.flow else 0,
            "events": self.flow.events if self.flow else 0,
            "rejected_cancels": self.flow.rejected_cancels if self.flow else 0,
            "mid": self.last_mid,
            "ahead_bid": self._ahead(self.bid_id),
            "ahead_ask": self._ahead(self.ask_id),
        }

    def force_episode(self, bid_offset, ask_offset):
        """Run one episode that always posts the given offsets. For tests."""
        obs, info = self.reset()
        total = 0.0
        done = False
        while not done:
            self._post(bid_offset, ask_offset)
            # step() also posts. Drive the book directly for a controlled quote.
            start_wealth = self._wealth()
            start_t = self.flow.t
            for _ in range(self.events_per_step):
                kind, _dt, receipts = self.flow.next_event()
                self._apply_receipts(receipts)
            dt = max(self.flow.t - start_t, 1e-6)
            reward = (self._wealth() - start_wealth) - self.phi * abs(self.inventory) * dt
            total += reward
            self.step_i += 1
            done = self.step_i >= self.episode_steps
        info = self._info()
        info["reward"] = total
        return info
