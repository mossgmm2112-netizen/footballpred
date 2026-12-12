"""Export everything the Android app needs into one JSON file.

    python export_app.py --out ../app-data

Run after `python main.py daily`. GitHub Actions does this automatically and publishes the file on the
`data` branch, where the app downloads it.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd

import config
import data
import engine
import players as pl
from models import CARD_LINES

UK = ZoneInfo("Europe/London")


def clean(o):
    """Make numpy/pandas values JSON-safe (NaN -> None)."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return None if math.isnan(float(o)) else round(float(o), 4)
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.isoformat()
    if o is pd.NaT or (not isinstance(o, (str, bool)) and o is not None and pd.isna(o)):
        return None
    return o


def avg(recs, k):
    v = [x[k] for x in recs if x.get(k) is not None and not pd.isna(x[k])]
    return float(np.mean(v)) if v else None


def team_block(fb, team, venue):
    recs = list(fb.team.get(team, []))
    l10 = recs[-10:]
    ven = [x for x in recs if x["venue"] == venue][-10:]
    return {
        "elo": fb.elo.get(team), "form": fb.form_string(team),
        "stats": {"ppg": avg(l10, "pts"), "ppg_venue": avg(ven, "pts"), "gf": avg(l10, "gf"), "ga": avg(l10, "ga"),
                  "shots": avg(l10, "sf"), "sot": avg(l10, "stf"), "sot_against": avg(l10, "sta"), "corners": avg(l10, "cf"),
                  "fouls": avg(l10, "fouls_for"), "cards": avg(l10, "cards_for")},
        "recent": [{"date": f"{x['date']:%Y-%m-%d}", "venue": x["venue"], "opp": x["opp"], "gf": int(x["gf"]), "ga": int(x["ga"]),
                    "result": x["result"]} for x in recs[-8:][::-1]],
    }


def ref_block(fb, ref, F):
    if not ref or ref not in fb.ref:
        return None
    rows = list(fb.ref[ref])
    return {"name": ref, "games": len(rows), "cards_pg": float(np.nanmean([x["cards"] for x in rows])),
            "fouls_pg": float(np.nanmean([x["fouls"] for x in rows])), "card_index": 100 * float(F["ref_card_ratio"].iloc[0]),
            "home_win_pct": 100 * float(np.mean([x["home_win"] for x in rows])),
            "recent": [{"date": f"{x['date']:%Y-%m-%d}", "match": f"{x['home']} v {x['away']}", "score": x["score"],
                        "cards": x["cards"]} for x in rows[-6:][::-1]]}


def h2h_block(matches, h, a):
    hh = matches[((matches["home"] == h) & (matches["away"] == a)) | ((matches["home"] == a) & (matches["away"] == h))]
    hh = hh.sort_values("date", ascending=False)
    if hh.empty:
        return None
    hw = int((((hh["home"] == h) & (hh["fthg"] > hh["ftag"])) | ((hh["away"] == h) & (hh["ftag"] > hh["fthg"]))).sum())
    aw = int((((hh["home"] == a) & (hh["fthg"] > hh["ftag"])) | ((hh["away"] == a) & (hh["ftag"] > hh["fthg"]))).sum())
    tg = hh["fthg"] + hh["ftag"]
    return {"home_wins": hw, "away_wins": aw, "draws": int((hh["fthg"] == hh["ftag"]).sum()), "goals_pg": float(tg.mean()),
            "over25_pct": 100 * float((tg > 2.5).mean()), "btts_pct": 100 * float(((hh["fthg"] > 0) & (hh["ftag"] > 0)).mean()),
            "cards_pg": float(hh["cards"].mean()),
            "games": [{"date": f"{r.date:%Y-%m-%d}", "home": r.home, "away": r.away, "score": f"{int(r.fthg)}-{int(r.ftag)}"}
                      for r in hh.head(6).itertuples()]}


def player_block(players_df, matches, season, team, team_xg, card_factor):
    if players_df.empty:
        return None
    m = matches[matches["season"] == season]
    games = int(((m["home"] == team) | (m["away"] == team)).sum())
    t, missing = pl.team_player_predictions(players_df, team, games, team_xg, card_factor)
    if t.empty:
        return None
    avail = t[t["avail"] > 0].head(14)
    out = t[t["avail"] < 1]
    return {"missing_attack": missing,
            "players": [{"name": r["player"], "pos": r["pos"], "exp_min": r["exp_min"], "p_score": r["p_score"], "p_assist": r["p_assist"],
                         "p_card": r["p_card"], "goals": r["goals"], "xg": r.get("xg"), "status": pl.status_label(r)} for r in avail.to_dict("records")],
            "out": [{"name": r["player"], "status": pl.status_label(r), "news": r["news"] if isinstance(r["news"], str) else ""}
                    for r in out.to_dict("records")]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="../app-data")
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    art = joblib.load(config.ARTIFACTS)
    model, fb = art["model"], art["builder"]
    matches, _ = data.load()
    preds = pd.read_csv(config.PREDICTIONS_CSV, parse_dates=["date"]) if config.PREDICTIONS_CSV.exists() else pd.DataFrame()
    players_df = pd.read_csv(config.PLAYERS_CSV) if config.PLAYERS_CSV.exists() else pd.DataFrame()
    if not players_df.empty:
        players_df["news"] = players_df["news"].fillna("").astype(str)
    season = matches["season"].max()
    now = pd.Timestamp.now(tz=UK)

    items = []
    if not preds.empty:
        cands = engine.bet_candidates(preds, config.MIN_EDGE, config.MAX_ODDS)
        for r in preds.to_dict("records"):
            t = r["time"] if isinstance(r["time"], str) else "15:00"
            ko = pd.Timestamp(f"{r['date']:%Y-%m-%d} {t}").tz_localize(UK, ambiguous=False, nonexistent="shift_forward")
            if ko + pd.Timedelta(hours=3) < now:
                continue
            ref = r["referee"] if isinstance(r["referee"], str) else None
            F = pd.DataFrame([fb.features_for(r["div"], r["season"], r["date"], r["home"], r["away"], ref)])
            lg = float(F["league_cards_avg"].iloc[0])
            cf = r["exp_cards"] / lg if lg else 1.0
            vals = cands[(cands["date"] == r["date"]) & (cands["home"] == r["home"]) & (cands["away"] == r["away"])]
            items.append({
                "id": f"{r['div']}_{r['date']:%Y%m%d}_{r['home']}_{r['away']}",
                "div": r["div"], "league": config.LEAGUES.get(r["div"], r["div"]),
                "kickoff": ko.astimezone(timezone.utc).isoformat(), "home": r["home"], "away": r["away"], "referee": ref,
                "xg_home": r["xg_home"], "xg_away": r["xg_away"],
                "p": {k: r.get(f"p_{k}") for k in ("home", "draw", "away", "over25", "under25", "btts")},
                "p_raw": {k: r.get(f"p_{k}_raw") for k in ("home", "draw", "away", "over25")},
                "market": {k: r.get(f"mp_{k}") for k in ("home", "draw", "away", "over25")},
                "odds": {"home": r.get("bet_h"), "draw": r.get("bet_d"), "away": r.get("bet_a"), "over25": r.get("bet_o25"), "under25": r.get("bet_u25")},
                "cards": {"expected": r["exp_cards"], "league_avg": lg, **{f"over{l}": r.get(f"p_cards_over{l}") for l in CARD_LINES}},
                "value": [{"selection": v["selection"], "odds": v["odds"], "edge": v["edge"], "model_prob": v["model_prob"]} for v in vals.to_dict("records")],
                "top_scores": [[s, p] for s, p in model.top_scores(r["xg_home"], r["xg_away"], 6)],
                "home_team": team_block(fb, r["home"], "H"), "away_team": team_block(fb, r["away"], "A"),
                "ref": ref_block(fb, ref, F), "h2h": h2h_block(matches, r["home"], r["away"]),
                "players_home": player_block(players_df, matches, season, r["home"], r["xg_home"], cf),
                "players_away": player_block(players_df, matches, season, r["away"], r["xg_away"], cf),
            })

    summary = {}
    sp = config.BACKTEST_DIR / "summary.json"
    if sp.exists():
        s = json.loads(sp.read_text())
        summary = {k: s.get(k) for k in ("matches", "seasons", "blend_weights", "1x2_logloss_raw", "1x2_logloss_blend",
                                          "1x2_logloss_market", "flat_roi_pct", "avg_clv_pct", "bets", "best_setting")}
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(), "season": season, "leagues": config.LEAGUES,
        "model": {"rho": model.rho, "card_alpha": model.card_alpha, "blend_weights": art.get("blend_weights")},
        "settings": {"min_edge": config.MIN_EDGE, "max_odds": config.MAX_ODDS},
        "aliases": config.TEAM_ALIASES, "backtest": summary, "matches": items,
        "player_status": pl.read_status(),
    }
    (out_dir / "predictions.json").write_text(json.dumps(clean(payload), separators=(",", ":")))
    print(f"Exported {len(items)} matches to {out_dir / 'predictions.json'}")


if __name__ == "__main__":
    main()
