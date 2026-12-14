"""Action-conditioned JEPA and a reconstruction autoencoder."""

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
    def __init__(self, latent=C.JEPA_LATENT, hidden=C.JEPA_HIDDEN, use_action=True, use_vicreg=True):
        super().__init__()
        in_dim = C.JEPA_WINDOW * OBS_DIM
        self.use_vicreg = use_vicreg
        self.context = Encoder(in_dim, latent, hidden)
        self.target = Encoder(in_dim, latent, hidden)
        self.target.load_state_dict(self.context.state_dict())
        for parameter in self.target.parameters():
            parameter.requires_grad = False
        self.predictor = Predictor(latent, N_ACTIONS, hidden, use_action)

    def loss(self, context, action, future):
        z_c = self.context(context)
        z_p = self.predictor(z_c, action)
        with torch.no_grad():
            z_t = self.target(future)
        invariance = (z_p - z_t).pow(2).mean()
        if not self.use_vicreg:
            return invariance, z_c
        std = torch.sqrt(z_c.var(dim=0, unbiased=False) + 1e-4)
        variance = torch.relu(1.0 - std).mean()
        centered = z_c - z_c.mean(dim=0, keepdim=True)
        cov = (centered.T @ centered) / max(z_c.shape[0] - 1, 1)
        off = cov.pow(2)
        off = off - torch.diag(torch.diag(off))
        covariance = off.mean()
        return invariance + C.VICREG_VAR * variance + C.VICREG_COV * covariance, z_c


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


def train_jepa(context, actions, future, seed, use_ema=True, use_action=True, use_vicreg=True, latent=C.JEPA_LATENT, epochs=C.JEPA_EPOCHS):
    torch.manual_seed(seed)
    model = JEPA(latent=latent, use_action=use_action, use_vicreg=use_vicreg)
    opt = torch.optim.Adam(list(model.context.parameters()) + list(model.predictor.parameters()), lr=C.JEPA_LR)
    rng = np.random.default_rng(seed)
    ctx = torch.tensor(context, dtype=torch.float32)
    act = torch.tensor(actions, dtype=torch.int64)
    fut = torch.tensor(future, dtype=torch.float32)
    last = None
    for _epoch in range(epochs):
        for batch in _batches(ctx.shape[0], C.JEPA_BATCH, rng):
            if len(batch) < 2:
                continue
            b = torch.tensor(batch, dtype=torch.int64)
            loss, _z = model.loss(ctx[b], act[b], fut[b])
            if not torch.isfinite(loss):
                continue
            opt.zero_grad()
            loss.backward()
            opt.step()
            _ema(model.target, model.context, C.JEPA_EMA if use_ema else 0.0)
            last = float(loss.item())
    model.eval()
    return model, last


def train_ae(windows, seed, latent=C.JEPA_LATENT, epochs=C.JEPA_EPOCHS):
    torch.manual_seed(seed)
    model = Autoencoder(latent=latent)
    opt = torch.optim.Adam(model.parameters(), lr=C.JEPA_LR)
    rng = np.random.default_rng(seed)
    data = torch.tensor(windows, dtype=torch.float32)
    last = None
    for _epoch in range(epochs):
        for batch in _batches(data.shape[0], C.JEPA_BATCH, rng):
            b = torch.tensor(batch, dtype=torch.int64)
            loss, _z = model.loss(data[b])
            opt.zero_grad()
            loss.backward()
            opt.step()
            last = float(loss.item())
    model.eval()
    return model, last


def encode_window(encoder, window):
    flat = torch.from_numpy(np.asarray(window, dtype=np.float32).reshape(1, -1))
    with torch.no_grad():
        z = encoder(flat)
    return z.numpy()[0]


def latent_encode(encoder):
    def encode(window):
        return encode_window(encoder, window).astype(np.float32)

    return encode


@torch.no_grad()
def predict_scores(model, z, probe):
    z = torch.from_numpy(np.asarray(z, dtype=np.float32)).unsqueeze(0).repeat(N_ACTIONS, 1)
    actions = torch.arange(N_ACTIONS)
    pred = model.predictor(z, actions).numpy()
    return pred @ probe[:-1] + probe[-1]


class Planner:
    def __init__(self, model, probe):
        self.model = model
        self.probe = np.asarray(probe, dtype=np.float32)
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
        z = encode_window(self.model.context, self.window)
        scores = predict_scores(self.model, z, self.probe)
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
