"""Goals model (-> 1X2, over/under, BTTS, scores) and cards model (-> card over/unders).

Each target is predicted by an ensemble of a Poisson GLM (stable) and a LightGBM
Poisson model (picks up non-linear effects); the two predictions are averaged.
Match outcome probabilities come from a Dixon-Coles adjusted Poisson score matrix.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from scipy.optimize import minimize_scalar
from scipy.stats import nbinom, poisson
from sklearn.impute import SimpleImputer
from sklearn.linear_model import PoissonRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

CARD_LINES = [3.5, 4.5, 5.5]
MAX_GOALS = 10


class PoissonEnsemble:
    def __init__(self, seed: int = 0):
        self.glm = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                                 PoissonRegressor(alpha=0.005, max_iter=2000))
        self.gbm = LGBMRegressor(objective="poisson", n_estimators=400, learning_rate=0.02, num_leaves=8,
                                 min_child_samples=50, subsample=0.8, subsample_freq=1,
                                 colsample_bytree=0.8, reg_lambda=5.0, random_state=seed, verbose=-1)

    def fit(self, X, y, sample_weight=None):
        self.glm.fit(X, y, poissonregressor__sample_weight=sample_weight)
        self.gbm.fit(X, y, sample_weight=sample_weight)
        return self

    def predict(self, X):
        return np.clip(0.5 * self.glm.predict(X) + 0.5 * self.gbm.predict(X), 0.05, None)


def dc_tau(x, y, lh, la, rho):
    t = np.ones_like(lh, dtype=float)
    t = np.where((x == 0) & (y == 0), 1 - lh * la * rho, t)
    t = np.where((x == 0) & (y == 1), 1 + lh * rho, t)
    t = np.where((x == 1) & (y == 0), 1 + la * rho, t)
    t = np.where((x == 1) & (y == 1), 1 - rho, t)
    return t


def score_matrix(lh: float, la: float, rho: float) -> np.ndarray:
    g = np.arange(MAX_GOALS + 1)
    m = np.outer(poisson.pmf(g, lh), poisson.pmf(g, la))
    m[0, 0] *= 1 - lh * la * rho
    m[0, 1] *= 1 + lh * rho
    m[1, 0] *= 1 + la * rho
    m[1, 1] *= 1 - rho
    m = np.clip(m, 0, None)
    return m / m.sum()


class MatchModel:
    def __init__(self, features: list[str]):
        self.features = features

    def fit(self, X: pd.DataFrame, matches: pd.DataFrame, sample_weight=None):
        X = X[self.features]
        sw = None if sample_weight is None else np.asarray(sample_weight, float)
        hg, ag = matches["fthg"].to_numpy(float), matches["ftag"].to_numpy(float)
        self.home = PoissonEnsemble(1).fit(X, hg, sw)
        self.away = PoissonEnsemble(2).fit(X, ag, sw)

        # Dixon-Coles rho: corrects independent-Poisson's under-estimate of low-scoring draws
        lh, la = self.home.predict(X), self.away.predict(X)
        low = (hg <= 1) & (ag <= 1)

        def nll(rho):
            t = dc_tau(hg[low], ag[low], lh[low], la[low], rho)
            return -np.sum(np.log(np.clip(t, 1e-9, None)))

        self.rho = float(minimize_scalar(nll, bounds=(-0.25, 0.25), method="bounded").x)

        # Cards: Poisson mean + negative-binomial dispersion (cards are more variable than Poisson)
        ok = matches["cards"].notna().to_numpy()
        self.cards = PoissonEnsemble(3).fit(X[ok], matches["cards"].to_numpy(float)[ok], None if sw is None else sw[ok])
        mu = self.cards.predict(X[ok])
        y = matches["cards"].to_numpy(float)[ok]
        self.card_alpha = float(max(1e-3, np.mean(((y - mu) ** 2 - mu) / mu ** 2)))
        return self

    def predict(self, X: pd.DataFrame) -> pd.DataFrame:
        X = X[self.features]
        lh, la, lc = self.home.predict(X), self.away.predict(X), self.cards.predict(X)
        rows = []
        for h, a, c in zip(lh, la, lc):
            m = score_matrix(h, a, self.rho)
            i, j = np.indices(m.shape)
            r = dict(xg_home=h, xg_away=a,
                     p_home=m[i > j].sum(), p_draw=np.trace(m), p_away=m[i < j].sum(),
                     p_over25=m[(i + j) > 2.5].sum(), p_btts=m[(i > 0) & (j > 0)].sum(),
                     exp_cards=c)
            r["p_under25"] = 1 - r["p_over25"]
            n = 1 / self.card_alpha
            p = n / (n + c)
            for line in CARD_LINES:
                r[f"p_cards_over{line}"] = 1 - nbinom.cdf(int(line), n, p)
            rows.append(r)
        return pd.DataFrame(rows, index=X.index)

    def top_scores(self, lh: float, la: float, k: int = 6) -> list[tuple[str, float]]:
        m = score_matrix(lh, la, self.rho)
        flat = [(f"{i}-{j}", m[i, j]) for i in range(m.shape[0]) for j in range(m.shape[1])]
        return sorted(flat, key=lambda t: -t[1])[:k]


def devig(*odds):
    """Bookmaker odds -> fair probabilities (proportional margin removal)."""
    inv = np.vstack([1 / np.asarray(o, float) for o in odds])
    return inv / inv.sum(axis=0)
