"""PyTorch PPO on raw features, a small feature set, or a frozen encoder."""

import numpy as np
import torch
from torch import nn

from research import config as C
from research.features import N_ACTIONS, OBS_DIM


class ActorCritic(nn.Module):
    def __init__(self, obs_dim, n_actions):
        super().__init__()
        self.body = nn.Sequential(
            nn.Linear(obs_dim, 64),
            nn.Tanh(),
            nn.Linear(64, 64),
            nn.Tanh(),
        )
        self.policy = nn.Linear(64, n_actions)
        self.value = nn.Linear(64, 1)

    def forward(self, obs):
        hidden = self.body(obs)
        return self.policy(hidden), self.value(hidden).squeeze(-1)


class FeatureAgent:
    """Greedy policy at evaluation. `encode` maps a window of raw observations."""

    def __init__(self, net, encode):
        self.net = net
        self.encode = encode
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
        feature = self.encode(self.window)
        with torch.no_grad():
            logits, _value = self.net(torch.from_numpy(feature).float().unsqueeze(0))
        return int(torch.argmax(logits, dim=-1).item())


def identity_encode(window):
    return np.asarray(window[-1], dtype=np.float32)


def gk_encode(window):
    obs = window[-1]
    trend = float(obs[15] - obs[16])
    return np.array([obs[3], obs[0], trend], dtype=np.float32)


def train_ppo(make_env, seed, encode=None, obs_dim=None):
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    encode = encode or identity_encode
    if obs_dim is None:
        obs_dim = int(np.asarray(encode(np.zeros((C.JEPA_WINDOW, OBS_DIM), dtype=np.float32))).shape[0])
    net = ActorCritic(obs_dim, N_ACTIONS)
    opt = torch.optim.Adam(net.parameters(), lr=C.PPO_LR)
    env = make_env(seed)
    obs, _info = env.reset(seed=seed)
    window = np.repeat(obs[None, :], C.JEPA_WINDOW, axis=0)
    curve = []
    episode_return = 0.0
    for _update in range(C.PPO_UPDATES):
        feats, actions, logps, rewards, values, dones = [], [], [], [], [], []
        update_reward = 0.0
        for _t in range(C.PPO_ROLLOUT):
            feature = encode(window).astype(np.float32)
            tensor = torch.from_numpy(feature).unsqueeze(0)
            logits, value = net(tensor)
            dist = torch.distributions.Categorical(logits=logits)
            action = dist.sample()
            obs, reward, terminated, truncated, _info = env.step(int(action.item()))
            done = bool(terminated or truncated)
            feats.append(feature)
            actions.append(int(action.item()))
            logps.append(float(dist.log_prob(action).item()))
            rewards.append(float(reward))
            values.append(float(value.item()))
            dones.append(done)
            episode_return += reward
            update_reward += reward
            window = np.roll(window, -1, axis=0)
            window[-1] = obs
            if done:
                episode_return = 0.0
                obs, _info = env.reset()
                window = np.repeat(obs[None, :], C.JEPA_WINDOW, axis=0)
        with torch.no_grad():
            bootstrap = 0.0 if dones[-1] else float(net(torch.from_numpy(encode(window).astype(np.float32)).unsqueeze(0))[1].item())
        advantages = np.zeros(len(rewards), dtype=np.float64)
        gae = 0.0
        next_value = bootstrap
        for i in range(len(rewards) - 1, -1, -1):
            mask = 0.0 if dones[i] else 1.0
            delta = rewards[i] + C.PPO_GAMMA * next_value * mask - values[i]
            gae = delta + C.PPO_GAMMA * C.PPO_LAMBDA * mask * gae
            advantages[i] = gae
            next_value = values[i]
        returns = advantages + np.asarray(values)
        adv = torch.tensor(advantages, dtype=torch.float32)
        adv = (adv - adv.mean()) / (adv.std() + 1e-8)
        ret = torch.tensor(returns, dtype=torch.float32)
        feat_t = torch.tensor(np.asarray(feats), dtype=torch.float32)
        act_t = torch.tensor(actions, dtype=torch.int64)
        old_logp = torch.tensor(logps, dtype=torch.float32)
        index = np.arange(len(rewards))
        for _epoch in range(C.PPO_EPOCHS):
            rng.shuffle(index)
            for start in range(0, len(index), C.PPO_MINIBATCH):
                batch = index[start:start + C.PPO_MINIBATCH]
                if batch.size == 0:
                    continue
                b = torch.tensor(batch, dtype=torch.int64)
                logits, value = net(feat_t[b])
                dist = torch.distributions.Categorical(logits=logits)
                logp = dist.log_prob(act_t[b])
                ratio = torch.exp(logp - old_logp[b])
                clipped = torch.clamp(ratio, 1.0 - C.PPO_CLIP, 1.0 + C.PPO_CLIP) * adv[b]
                policy_loss = -torch.min(ratio * adv[b], clipped).mean()
                value_loss = 0.5 * (value - ret[b]).pow(2).mean()
                entropy = dist.entropy().mean()
                loss = policy_loss + value_loss - C.PPO_ENTROPY * entropy
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(net.parameters(), 0.5)
                opt.step()
        curve.append(update_reward / max(C.PPO_ROLLOUT, 1))
    net.eval()
    return FeatureAgent(net, encode), {"curve": [float(x) for x in curve], "obs_dim": obs_dim}
