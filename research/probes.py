"""Converged, standardized linear probes. Same solver for every representation."""

import numpy as np
from scipy import stats
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.preprocessing import StandardScaler


def auc_score(y, score):
    y = np.asarray(y)
    if y.size == 0 or y.min() == y.max():
        return None
    ranks = stats.rankdata(score)
    n_pos = float((y == 1).sum())
    n_neg = float((y == 0).sum())
    if n_pos == 0 or n_neg == 0:
        return None
    return float((ranks[y == 1].sum() - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg))


def r2_score(y, pred):
    y = np.asarray(y, dtype=np.float64)
    total = float(np.sum((y - y.mean()) ** 2))
    if total <= 1e-12:
        return None
    return float(1.0 - np.sum((y - pred) ** 2) / total)


def _fit_logistic(x_train, y_train, x_test):
    scaler = StandardScaler()
    train = scaler.fit_transform(x_train)
    test = scaler.transform(x_test)
    model = LogisticRegression(
        solver="lbfgs",
        max_iter=1000,
        random_state=0,
    )
    model.fit(train, y_train.astype(int))
    return model.predict_proba(test)[:, 1]


def _fit_ridge(x_train, y_train, x_test):
    scaler = StandardScaler()
    train = scaler.fit_transform(x_train)
    test = scaler.transform(x_test)
    model = Ridge(alpha=1.0, random_state=0)
    model.fit(train, y_train)
    return model.predict(test)


def episode_scores(x_train, y_train, x_test, y_test, episodes, metric):
    """One score per test episode. Episodes with a single class are omitted for AUC."""
    if metric == "auc":
        if len(np.unique(y_train)) < 2:
            return []
        pred = _fit_logistic(x_train, y_train, x_test)
        score_fn = auc_score
    else:
        pred = _fit_ridge(x_train, y_train, x_test)
        score_fn = r2_score
    out = {}
    for episode in np.unique(episodes):
        mask = episodes == episode
        value = score_fn(y_test[mask], pred[mask])
        if value is not None:
            out[int(episode)] = float(value)
    return out
