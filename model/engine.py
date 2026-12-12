"""Training, walk-forward backtest and predictions for upcoming fixtures."""
from __future__ import annotations

import json

import joblib
import numpy as np
import pandas as pd

import config
from features import FeatureBuilder
from models import MatchModel, devig

# selection -> (model prob column, bet odds column, market odds columns for de-vig, closing odds column)
MARKETS = {
    "Home":      ("p_home", "bet_h", ("mkt_h", "mkt_d", "mkt_a"), 0, "close_h"),
    "Draw":      ("p_draw", "bet_d", ("mkt_h", "mkt_d", "mkt_a"), 1, "close_d"),
    "Away":      ("p_away", "bet_a", ("mkt_h", "mkt_d", "mkt_a"), 2, "close_a"),
    "Over 2.5":  ("p_over25", "bet_o25", ("mkt_o25", "mkt_u25"), 0, "close_o25"),
    "Under 2.5": ("p_under25", "bet_u25", ("mkt_o25", "mkt_u25"), 1, "close_u25"),
}
ID_COLS = ["div", "season", "date", "time", "home", "away", "referee"]


def build_features(matches: pd.DataFrame) -> tuple[FeatureBuilder, pd.DataFrame]:
    fb = FeatureBuilder()
    return fb, fb.process(matches)


def trainable(matches: pd.DataFrame, feats: pd.DataFrame) -> pd.Series:
    return ((feats["h_n_games"] >= config.MIN_PRIOR_GAMES) & (feats["a_n_games"] >= config.MIN_PRIOR_GAMES)
            & matches["fthg"].notna())


def add_market_probs(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for cols, names in ((("mkt_h", "mkt_d", "mkt_a"), ("mp_home", "mp_draw", "mp_away")),
                        (("mkt_o25", "mkt_u25"), ("mp_over25", "mp_under25"))):
        if all(c in df for c in cols):
            p = devig(*[df[c] for c in cols])
            for k, n in enumerate(names):
                df[n] = p[k]
        else:
            for n in names:
                df[n] = np.nan
    return df


def bet_candidates(df: pd.DataFrame, min_edge=config.MIN_EDGE, max_odds=config.MAX_ODDS) -> pd.DataFrame:
    """One row per (match, selection) where the model sees value at the bookmaker's price."""
    out = []
    for sel, (pcol, ocol, _, _, ccol) in MARKETS.items():
        if ocol not in df:
            continue
        sub = df[ID_COLS + [c for c in ("fthg", "ftag") if c in df]].copy()
        sub["selection"] = sel
        sub["model_prob"] = df[pcol]
        sub["market_prob"] = df["mp_" + pcol[2:]]
        sub["odds"] = df[ocol]
        sub["close_odds"] = df[ccol] if ccol in df else np.nan
        sub["edge"] = sub["model_prob"] * sub["odds"] - 1
        out.append(sub)
    if not out:
        return pd.DataFrame()
    c = pd.concat(out, ignore_index=True)
    return c[(c["edge"] >= min_edge) & (c["odds"] <= max_odds) & c["odds"].notna()].sort_values(["date", "edge"], ascending=[True, False])


def kelly_stake(prob, odds, bankroll, fraction=config.KELLY_FRACTION, cap=config.MAX_STAKE_PCT):
    k = (prob * odds - 1) / (odds - 1)
    return float(np.clip(k * fraction, 0, cap) * bankroll)


def settle(sel: str, hg: float, ag: float) -> float | None:
    if pd.isna(hg) or pd.isna(ag):
        return None
    return float({"Home": hg > ag, "Draw": hg == ag, "Away": hg < ag,
                  "Over 2.5": hg + ag > 2.5, "Under 2.5": hg + ag < 2.5}[sel])


# ------------------------------------------------------------------ training helpers
def recency_weights(dates: pd.Series, ref_date) -> np.ndarray:
    age_years = (pd.Timestamp(ref_date) - pd.to_datetime(dates)).dt.days.clip(lower=0) / 365.25
    return (0.5 ** (age_years / config.RECENCY_HALF_LIFE_YEARS)).to_numpy()


def fit_model(feats: pd.DataFrame, matches: pd.DataFrame, mask: pd.Series, ref_date) -> MatchModel:
    w = recency_weights(matches.loc[mask, "date"], ref_date)
    return MatchModel(list(feats.columns)).fit(feats[mask], matches[mask], w)


# ------------------------------------------------------------------ market blending
BLEND_GROUPS = {
    "1x2": (["p_home", "p_draw", "p_away"], ["mp_home", "mp_draw", "mp_away"]),
    "ou25": (["p_over25", "p_under25"], ["mp_over25", "mp_under25"]),
}
BLEND_FILE = config.BACKTEST_DIR / "blend.json"


def _outcome_index(df: pd.DataFrame, group: str) -> np.ndarray:
    hg, ag = df["fthg"].to_numpy(), df["ftag"].to_numpy()
    if group == "1x2":
        return np.select([hg > ag, hg == ag], [0, 1], 2)
    return np.where(hg + ag > 2.5, 0, 1)


def _pool(pm: np.ndarray, pk: np.ndarray, w: float) -> np.ndarray:
    """Weighted geometric average of model (weight w) and market (1 - w) probabilities, renormalised."""
    lp = w * np.log(np.clip(pm, 1e-9, 1)) + (1 - w) * np.log(np.clip(pk, 1e-9, 1))
    e = np.exp(lp - lp.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


def apply_blend(df: pd.DataFrame, weights: dict) -> pd.DataFrame:
    """Keeps the pure model in *_raw columns and puts the blended probabilities in p_* (used everywhere else)."""
    df = df.copy()
    for g, (mc, kc) in BLEND_GROUPS.items():
        for c in mc:
            df[c + "_raw"] = df[c]
        w = weights.get(g)
        if w is None or not all(c in df for c in kc):
            continue
        pm, pk = df[mc].to_numpy(float), df[kc].to_numpy(float)
        has = ~np.isnan(pk).any(axis=1)
        out = pm.copy()
        if has.any():
            out[has] = _pool(pm[has], pk[has], w)
        df[mc] = out
    return df


def fit_blend_weights(P: pd.DataFrame) -> dict:
    """Pick the model weight (0 = market only, 1 = model only) that minimises log loss on out-of-sample predictions."""
    out = {}
    for g, (mc, kc) in BLEND_GROUPS.items():
        ok = P[kc].notna().all(axis=1).to_numpy()
        if ok.sum() < 300:
            out[g] = None
            continue
        pm, pk = P.loc[ok, mc].to_numpy(float), P.loc[ok, kc].to_numpy(float)
        y = _outcome_index(P[ok], g)
        idx = np.arange(len(y))
        best = min(np.arange(0, 1.0001, 0.05), key=lambda w: -np.mean(np.log(np.clip(_pool(pm, pk, w)[idx, y], 1e-12, 1))))
        out[g] = round(float(best), 2)
    return out


# ------------------------------------------------------------------ backtest
def _logloss(p):
    return float(-np.mean(np.log(np.clip(p, 1e-12, 1))))


def walk_forward(matches: pd.DataFrame, feats: pd.DataFrame) -> pd.DataFrame:
    """Out-of-sample predictions for every season from the third onward (each trained only on earlier seasons)."""
    seasons = sorted(matches["season"].unique())
    ok = trainable(matches, feats)
    preds = []
    for s in seasons[2:]:
        tr = ok & (matches["season"] < s)
        te = (matches["season"] == s) & matches["fthg"].notna()
        if tr.sum() < 1000 or te.sum() == 0:
            continue
        print(f"  season {s}: training on {tr.sum():,} matches, predicting {te.sum():,}")
        model = fit_model(feats, matches, tr, matches.loc[te, "date"].min())
        p = model.predict(feats[te])
        preds.append(pd.concat([matches.loc[te], p, feats.loc[te, ["league_cards_avg", "ref_games"]]], axis=1))
    if not preds:
        raise SystemExit("Not enough history to backtest.")
    return add_market_probs(pd.concat(preds))


def simulate_bets(P: pd.DataFrame, min_edge: float, max_odds: float) -> pd.DataFrame:
    bets = bet_candidates(P, min_edge, max_odds)
    if bets.empty:
        return bets
    bets["won"] = [settle(s, h, a) for s, h, a in zip(bets["selection"], bets["fthg"], bets["ftag"])]
    bets["pnl_flat"] = np.where(bets["won"] == 1, bets["odds"] - 1, -1.0)
    bets["clv"] = bets["odds"] / bets["close_odds"] - 1
    return bets.sort_values("date")


def _bet_stats(b: pd.DataFrame) -> dict:
    if b.empty:
        return dict(bets=0, roi_pct=np.nan, roi_low=np.nan, roi_high=np.nan, clv_pct=np.nan, hit_pct=np.nan)
    roi, se = b["pnl_flat"].mean(), b["pnl_flat"].std(ddof=1) / np.sqrt(len(b)) if len(b) > 1 else np.nan
    return dict(bets=len(b), roi_pct=100 * roi, roi_low=100 * (roi - 1.96 * se), roi_high=100 * (roi + 1.96 * se),
                clv_pct=100 * b["clv"].mean() if b["clv"].notna().any() else np.nan, hit_pct=100 * b["won"].mean())


def run_backtest(matches: pd.DataFrame, feats: pd.DataFrame, n_seasons=config.BACKTEST_SEASONS) -> dict:
    P = walk_forward(matches, feats)
    oos_seasons = sorted(P["season"].unique())
    eval_seasons = oos_seasons[1:][-n_seasons:]  # need at least one earlier out-of-sample season to learn the blend
    parts, weights_by_season = [], {}
    for s in eval_seasons:
        w = fit_blend_weights(P[P["season"] < s])
        weights_by_season[s] = w
        parts.append(apply_blend(P[P["season"] == s], w))
    B = pd.concat(parts)
    final_w = fit_blend_weights(P)  # used for live predictions
    config.BACKTEST_DIR.mkdir(parents=True, exist_ok=True)
    BLEND_FILE.write_text(json.dumps(final_w))

    summary = {"matches": int(len(B)), "seasons": [str(s) for s in eval_seasons],
               "blend_weights": final_w, "blend_weights_by_season": weights_by_season}
    # --- accuracy: raw model vs blended vs market ---
    for g, (mc, kc) in BLEND_GROUPS.items():
        ok = B[kc].notna().all(axis=1).to_numpy()
        y = _outcome_index(B[ok], g)
        idx = np.arange(len(y))
        summary[f"{g}_logloss_raw"] = _logloss(B.loc[ok, [c + "_raw" for c in mc]].to_numpy()[idx, y])
        summary[f"{g}_logloss_blend"] = _logloss(B.loc[ok, mc].to_numpy()[idx, y])
        summary[f"{g}_logloss_market"] = _logloss(B.loc[ok, kc].to_numpy()[idx, y])
    # keep the old key names the dashboard/CLI know about
    summary["1x2_logloss_model"] = summary["1x2_logloss_blend"]
    summary["1x2_logloss_market"] = summary["1x2_logloss_market"]
    summary["ou25_logloss_model"] = summary["ou25_logloss_blend"]

    cards = B["cards"].to_numpy(float)
    c_ok = ~np.isnan(cards)
    summary["cards_mae_model"] = float(np.mean(np.abs(B["exp_cards"].to_numpy()[c_ok] - cards[c_ok])))
    summary["cards_mae_league_avg"] = float(np.mean(np.abs(B["league_cards_avg"].to_numpy()[c_ok] - cards[c_ok])))
    for line in (3.5, 4.5, 5.5):
        summary[f"cards_over{line}_pred_rate"] = float(B[f"p_cards_over{line}"].to_numpy()[c_ok].mean())
        summary[f"cards_over{line}_actual_rate"] = float((cards[c_ok] > line).mean())

    # --- calibration of the probabilities actually used (blended 1X2) ---
    res = _outcome_index(B, "1x2")
    pm = B[["p_home", "p_draw", "p_away"]].to_numpy()
    flat_p, flat_y = pm.ravel(), (np.arange(3)[None, :] == res[:, None]).ravel()
    b = np.clip(np.digitize(flat_p, np.linspace(0, 1, 11)) - 1, 0, 9)
    calib = pd.DataFrame({"bin": b, "p": flat_p, "y": flat_y}).groupby("bin").agg(
        predicted=("p", "mean"), actual=("y", "mean"), n=("y", "size")).reset_index(drop=True)

    # --- tuning grid: which settings would have beaten the closing line? ---
    raw = B.copy()
    for mc, _ in BLEND_GROUPS.values():
        for c in mc:
            raw[c] = raw[c + "_raw"]
    rows = []
    for label, df in (("Blended with market", B), ("Model only", raw)):
        for me in (0.02, 0.03, 0.05, 0.08, 0.10, 0.15):
            for mo in (3.0, 6.0):
                rows.append({"probabilities": label, "min_edge_pct": int(me * 100), "max_odds": mo,
                             **_bet_stats(simulate_bets(df, me, mo))})
    tuning = pd.DataFrame(rows)
    good = tuning[(tuning["bets"] >= 150) & tuning["clv_pct"].notna()]
    if not good.empty:
        best = good.sort_values("clv_pct", ascending=False).iloc[0]
        summary["best_setting"] = {k: (v.item() if hasattr(v, "item") else v) for k, v in best.to_dict().items()}

    # --- the main simulation uses your configured settings ---
    probs = B if config.USE_MARKET_BLEND else raw
    bets = simulate_bets(probs, config.MIN_EDGE, config.MAX_ODDS)
    st_ = _bet_stats(bets)
    summary.update({"bets": st_["bets"], "flat_roi_pct": st_["roi_pct"], "hit_rate_pct": st_["hit_pct"],
                    "avg_clv_pct": None if np.isnan(st_["clv_pct"]) else st_["clv_pct"],
                    "flat_profit_units": float(bets["pnl_flat"].sum()) if len(bets) else 0.0})
    if len(bets):
        by_market = bets.groupby("selection").agg(bets=("pnl_flat", "size"), roi_pct=("pnl_flat", "mean"),
                                                  avg_odds=("odds", "mean"), avg_clv=("clv", "mean")).reset_index()
        by_market["roi_pct"] *= 100
        by_market["avg_clv"] *= 100
    else:
        by_market = pd.DataFrame(columns=["selection", "bets", "roi_pct", "avg_odds", "avg_clv"])

    (config.BACKTEST_DIR / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    calib.to_csv(config.BACKTEST_DIR / "calibration.csv", index=False)
    bets.to_csv(config.BACKTEST_DIR / "bets.csv", index=False)
    by_market.to_csv(config.BACKTEST_DIR / "by_market.csv", index=False)
    tuning.to_csv(config.BACKTEST_DIR / "tuning.csv", index=False)
    B.to_csv(config.BACKTEST_DIR / "predictions.csv", index=False)
    return summary


# ------------------------------------------------------------------ live predictions
def load_blend_weights() -> dict | None:
    if not config.USE_MARKET_BLEND:
        return None
    try:
        return json.loads(BLEND_FILE.read_text())
    except Exception:
        return None


def train_and_predict(matches: pd.DataFrame, fixtures: pd.DataFrame) -> pd.DataFrame:
    fb, feats = build_features(matches)
    features = list(feats.columns)
    ok = trainable(matches, feats)
    print(f"Training final model on {ok.sum():,} matches ...")
    model = fit_model(feats, matches, ok, matches["date"].max())
    weights = load_blend_weights()
    joblib.dump({"model": model, "builder": fb, "features": features, "trained_at": pd.Timestamp.now(),
                 "blend_weights": weights}, config.ARTIFACTS, compress=3)
    if config.USE_MARKET_BLEND and weights is None:
        print("  (No blend weights yet: run `python main.py backtest` once so the model can learn how much to trust the market.)")

    if fixtures is None or fixtures.empty:
        print("No upcoming fixtures found.")
        out = pd.DataFrame()
    else:
        fx = fixtures.copy()
        fx["referee"] = fx["referee"].where(fx["referee"].notna(), None)
        F = pd.DataFrame([fb.features_for(r["div"], r["season"], r["date"], r["home"], r["away"], r["referee"])
                          for r in fx.to_dict("records")], index=fx.index)
        out = add_market_probs(pd.concat([fx, model.predict(F), F[["ref_games", "ref_exp_cards", "elo_home", "elo_away"]]], axis=1))
        out = apply_blend(out, weights or {})
        out["form_home"] = [fb.form_string(t) for t in out["home"]]
        out["form_away"] = [fb.form_string(t) for t in out["away"]]
    out.to_csv(config.PREDICTIONS_CSV, index=False)
    print(f"Saved predictions for {len(out)} fixtures to {config.PREDICTIONS_CSV.name}")
    return out
