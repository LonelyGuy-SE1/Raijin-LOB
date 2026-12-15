"""Process-pool jobs. Each worker uses one torch thread."""

import numpy as np


def _build(spec, seed):
    from research.env import MarketMakingEnv
    from research.flow import ExpHawkes, Marks, poisson_kernel

    kernel = ExpHawkes(np.asarray(spec["mu"]), np.asarray(spec["alpha"]), np.asarray(spec["beta"]))
    if spec.get("poisson"):
        kernel = poisson_kernel(kernel)
    marks = Marks(spec["limit"], spec["cancel"], np.asarray(spec["sizes"]))
    kwargs = {}
    if spec.get("episode_steps"):
        kwargs["episode_steps"] = spec["episode_steps"]
    return MarketMakingEnv(
        kernel,
        marks,
        seed=seed,
        opponent=spec.get("opponent", "none"),
        state_dependent=spec.get("state", False),
        gate_params=spec.get("gate"),
        **kwargs,
    )


def _encode(spec):
    import torch
    from research.agents import gk_encode, identity_encode
    from research.jepa import Autoencoder, JEPA, encoder_latent, latent_encode

    kind = spec["kind"]
    if kind == "raw":
        from research.features import OBS_DIM
        return identity_encode, OBS_DIM
    if kind == "gk":
        return gk_encode, 3
    if kind == "jepa":
        model = JEPA(**spec["jepa_kwargs"])
        model.load_state_dict(spec["jepa_state"])
        model.eval()
        return latent_encode(model), spec["latent"]
    ae = Autoencoder(latent=spec["latent"])
    ae.load_state_dict(spec["ae_state"])
    ae.eval()
    return encoder_latent(ae.encoder), spec["latent"]


def train_job(spec):
    import torch
    torch.set_num_threads(1)
    from research.agents import train_ppo

    encode, obs_dim = _encode(spec)
    _agent, info = train_ppo(lambda seed: _build(spec, seed), spec["seed"], encode=encode, obs_dim=obs_dim)
    return {
        "seed": int(spec["seed"]),
        "kind": spec["kind"],
        "flow": spec["flow"],
        "curve": info["curve"],
        "state": _agent.net.state_dict(),
        "obs_dim": info["obs_dim"],
    }


def _policy(spec):
    import torch
    from research.agents import ActorCritic, FeatureAgent
    from research.baselines import Scripted, avellaneda_stoikov, fixed_spread, hold, join_touch, linear_inventory

    kind = spec["policy"]
    if kind == "hold":
        return Scripted(hold, "hold")
    if kind == "fixed":
        return Scripted(fixed_spread, "fixed")
    if kind == "join":
        return Scripted(join_touch, "join")
    if kind == "as":
        return Scripted(avellaneda_stoikov(*spec["as_params"]), "as")
    if kind == "lin":
        return Scripted(linear_inventory(*spec["lin_params"]), "lin")
    if kind == "planner":
        from research.jepa import JEPA, Planner
        model = JEPA(**spec["jepa_kwargs"])
        model.load_state_dict(spec["jepa_state"])
        model.eval()
        scaler, ridge = spec["scaler"], spec["ridge"]

        def score(pred, scaler=scaler, ridge=ridge):
            return ridge.predict(scaler.transform(pred))

        return Planner(model, score)
    encode, obs_dim = _encode(spec)
    net = ActorCritic(obs_dim, spec["n_actions"])
    net.load_state_dict(spec["state"])
    net.eval()
    return FeatureAgent(net, encode)


def eval_job(spec):
    import torch
    torch.set_num_threads(1)
    from research.eval import run_episode

    policy = _policy(spec)
    rows = []
    for episode in spec["episodes"]:
        env = _build(spec, episode)
        rows.append(run_episode(env, policy, episode))
    return {"policy": spec["policy"], "seed": spec.get("seed"), "flow": spec.get("flow"), "rows": rows}
