"""Action-conditioned JEPA with an optional regime/micro split."""

import numpy as np
import torch
from torch import nn

from research import config as C
from research.features import N_ACTIONS, OBS_DIM, join_action


class Encoder(nn.Module):
    def __init__(self, in_dim, latent, hidden):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(in_dim, hidden), nn.ReLU(), nn.Linear(hidden, latent))

    def forward(self, x):
        return self.net(x)


class Predictor(nn.Module):
    def __init__(self, latent, n_actions, hidden, use_action):
        super().__init__()
        self.use_action = use_action
        self.embed = nn.Embedding(n_actions, latent)
        self.net = nn.Sequential(nn.Linear(latent * 2, hidden), nn.ReLU(), nn.Linear(hidden, latent))

    def forward(self, z, action):
        extra = self.embed(action) if self.use_action else torch.zeros_like(z)
        return self.net(torch.cat([z, extra], dim=-1))


class JEPA(nn.Module):
    def __init__(self, latent=C.JEPA_LATENT, hidden=C.JEPA_HIDDEN, use_action=True, use_vicreg=True, split=True, use_ortho=True, use_cliff=True):
        super().__init__()
        self.split = bool(split)
        self.use_vicreg = use_vicreg
        self.use_ortho = bool(use_ortho) and self.split
        self.use_cliff = bool(use_cliff)
        self.regime_dim = C.JEPA_REGIME_DIM if self.split else 0
        in_dim = C.JEPA_WINDOW * OBS_DIM
        if self.split:
            micro_dim = latent - self.regime_dim
            self.regime = Encoder(4, self.regime_dim, hidden)
            self.micro = Encoder(in_dim, micro_dim, hidden)
            self.regime_t = Encoder(4, self.regime_dim, hidden)
            self.micro_t = Encoder(in_dim, micro_dim, hidden)
            self.regime_t.load_state_dict(self.regime.state_dict())
            self.micro_t.load_state_dict(self.micro.state_dict())
            for parameter in list(self.regime_t.parameters()) + list(self.micro_t.parameters()):
                parameter.requires_grad = False
        else:
            self.context = Encoder(in_dim, latent, hidden)
            self.target = Encoder(in_dim, latent, hidden)
            self.target.load_state_dict(self.context.state_dict())
            for parameter in self.target.parameters():
                parameter.requires_grad = False
        self.predictor = Predictor(latent, N_ACTIONS, hidden, use_action)

    def _slow(self, flat):
        window = flat.reshape(-1, C.JEPA_WINDOW, OBS_DIM)
        return torch.stack([
            window[:, :, 0].mean(dim=1),
            window[:, :, 1].mean(dim=1),
            window[:, :, 10].mean(dim=1),
            window[:, :, 3].mean(dim=1),
        ], dim=1)

    def encode(self, flat):
        if not self.split:
            return self.context(flat)
        return torch.cat([self.regime(self._slow(flat)), self.micro(flat)], dim=-1)

    def encode_target(self, flat):
        if not self.split:
            return self.target(flat)
        return torch.cat([self.regime_t(self._slow(flat)), self.micro_t(flat)], dim=-1)

    def online_parameters(self):
        if self.split:
            modules = (self.regime, self.micro, self.predictor)
        else:
            modules = (self.context, self.predictor)
        for module in modules:
            yield from module.parameters()

    def ema_update(self, tau):
        if self.split:
            _ema(self.regime_t, self.regime, tau)
            _ema(self.micro_t, self.micro, tau)
        else:
            _ema(self.target, self.context, tau)

    def loss(self, context, action, future, cliff=None):
        z_c = self.encode(context)
        z_p = self.predictor(z_c, action)
        with torch.no_grad():
            z_t = self.encode_target(future)
        total = (z_p - z_t).pow(2).mean()
        if self.use_vicreg and z_c.shape[0] > 1:
            std = torch.sqrt(z_c.var(dim=0, unbiased=False) + 1e-4)
            variance = torch.relu(1.0 - std).mean()
            centered = z_c - z_c.mean(dim=0, keepdim=True)
            cov = (centered.T @ centered) / max(z_c.shape[0] - 1, 1)
            off = cov.pow(2)
            off = off - torch.diag(torch.diag(off))
            total = total + C.VICREG_VAR * variance + C.VICREG_COV * off.mean()
        if self.use_ortho:
            z_r = z_c[:, :self.regime_dim]
            z_m = z_c[:, self.regime_dim:]
            z_r = z_r - z_r.mean(dim=0, keepdim=True)
            z_m = z_m - z_m.mean(dim=0, keepdim=True)
            cross = (z_r.T @ z_m) / max(z_c.shape[0] - 1, 1)
            total = total + C.ORTHO_WEIGHT * cross.pow(2).mean()
        if self.use_cliff and cliff is not None and bool(cliff.any()) and bool((~cliff).any()):
            dists = torch.cdist(z_c[cliff], z_c[~cliff])
            total = total + C.CLIFF_WEIGHT * torch.relu(1.0 - dists).mean()
        return total, z_c


class Autoencoder(nn.Module):
    def __init__(self, latent=C.JEPA_LATENT, hidden=C.JEPA_HIDDEN):
        super().__init__()
        in_dim = C.JEPA_WINDOW * OBS_DIM
        self.encoder = Encoder(in_dim, latent, hidden)
        self.decoder = nn.Sequential(nn.Linear(latent, hidden), nn.ReLU(), nn.Linear(hidden, in_dim))

    def loss(self, window):
        z = self.encoder(window)
        recon = self.decoder(z)
        return (recon - window).pow(2).mean(), z


def _ema(target, online, tau):
    with torch.no_grad():
        for dest, src in zip(target.parameters(), online.parameters()):
            dest.data.mul_(tau).add_(src.data, alpha=1.0 - tau)


def _batches(n, batch, rng):
    index = np.arange(n)
    rng.shuffle(index)
    for start in range(0, n, batch):
        yield index[start:start + batch]


def train_jepa(context, actions, future, seed, cliffs=None, use_ema=True, use_action=True, use_vicreg=True, split=True, use_ortho=True, use_cliff=True, latent=C.JEPA_LATENT, epochs=C.JEPA_EPOCHS):
    torch.manual_seed(seed)
    model = JEPA(latent=latent, use_action=use_action, use_vicreg=use_vicreg, split=split, use_ortho=use_ortho, use_cliff=use_cliff)
    opt = torch.optim.Adam(list(model.online_parameters()), lr=C.JEPA_LR)
    rng = np.random.default_rng(seed)
    ctx = torch.tensor(np.asarray(context), dtype=torch.float32)
    act = torch.tensor(np.asarray(actions), dtype=torch.int64)
    fut = torch.tensor(np.asarray(future), dtype=torch.float32)
    cliff_all = None if cliffs is None else torch.tensor(np.asarray(cliffs), dtype=torch.bool)
    last = None
    for _epoch in range(epochs):
        for batch in _batches(ctx.shape[0], C.JEPA_BATCH, rng):
            if len(batch) < 2:
                continue
            b = torch.tensor(batch, dtype=torch.int64)
            cliff = None if cliff_all is None else cliff_all[b]
            loss, _z = model.loss(ctx[b], act[b], fut[b], cliff)
            if not torch.isfinite(loss):
                continue
            opt.zero_grad()
            loss.backward()
            opt.step()
            model.ema_update(C.JEPA_EMA if use_ema else 0.0)
            last = float(loss.item())
    model.eval()
    return model, last


def train_ae(windows, seed, latent=C.JEPA_LATENT, epochs=C.JEPA_EPOCHS):
    torch.manual_seed(seed)
    model = Autoencoder(latent=latent)
    opt = torch.optim.Adam(model.parameters(), lr=C.JEPA_LR)
    rng = np.random.default_rng(seed)
    data = torch.tensor(np.asarray(windows), dtype=torch.float32)
    last = None
    for _epoch in range(epochs):
        for batch in _batches(data.shape[0], C.JEPA_BATCH, rng):
            if len(batch) < 2:
                continue
            b = torch.tensor(batch, dtype=torch.int64)
            loss, _z = model.loss(data[b])
            if not torch.isfinite(loss):
                continue
            opt.zero_grad()
            loss.backward()
            opt.step()
            last = float(loss.item())
    model.eval()
    return model, last


def encode_window(model, window):
    flat = torch.from_numpy(np.asarray(window, dtype=np.float32).reshape(1, -1))
    with torch.no_grad():
        z = model.encode(flat)
    return z.numpy()[0]


def latent_encode(model):
    def encode(window):
        return encode_window(model, window).astype(np.float32)

    return encode


def encoder_latent(module):
    def encode(window):
        flat = torch.from_numpy(np.asarray(window, dtype=np.float32).reshape(1, -1))
        with torch.no_grad():
            return module(flat).numpy()[0].astype(np.float32)

    return encode


@torch.no_grad()
def embed_batch(model, windows):
    flat = torch.tensor(np.asarray(windows), dtype=torch.float32)
    return model.encode(flat).numpy()


@torch.no_grad()
def predict_all(model, z):
    z = torch.from_numpy(np.asarray(z, dtype=np.float32)).unsqueeze(0).repeat(N_ACTIONS, 1)
    actions = torch.arange(N_ACTIONS)
    return model.predictor(z, actions).numpy()


class Planner:
    def __init__(self, model, score_fn):
        self.model = model
        self.score_fn = score_fn
        self.window = None
        self.fresh = False

    def reset(self, obs):
        self.window = np.repeat(obs[None, :], C.JEPA_WINDOW, axis=0)
        self.fresh = True

    def act(self, ctx):
        if not self.fresh:
            self.window = np.roll(self.window, -1, axis=0)
            self.window[-1] = ctx.obs
        self.fresh = False
        z = encode_window(self.model, self.window)
        scores = np.asarray(self.score_fn(predict_all(self.model, z)), dtype=np.float64)
        if float(scores.max() - scores.min()) < 1e-5:
            return join_action()
        return int(np.argmax(scores))


def latent_stats(z):
    z = np.asarray(z, dtype=np.float64)
    if z.ndim != 2 or z.shape[0] < 2 or not np.isfinite(z).all():
        dim = int(z.shape[1]) if z.ndim == 2 else 0
        return {"mean_std": None, "min_std": None, "effective_rank": None, "dim": dim}
    std = z.std(axis=0)
    cov = np.cov(z, rowvar=False)
    evals = np.clip(np.linalg.eigvalsh(np.atleast_2d(cov)), 0.0, None)
    total = float(evals.sum())
    if total <= 0:
        rank = 0.0
    else:
        p = evals / total
        p = p[p > 0]
        rank = float(np.exp(-(p * np.log(p)).sum()))
    return {"mean_std": float(std.mean()), "min_std": float(std.min()), "effective_rank": rank, "dim": int(z.shape[1])}
