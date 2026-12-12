"""Command line entry point.

    python main.py update     # download latest results + fixtures
    python main.py backtest   # walk-forward test of the model against the bookmakers
    python main.py predict    # train on everything and predict upcoming fixtures
    python main.py all        # update + backtest + predict
    python main.py daily      # update + predict (what you'd schedule every morning)

Then open the dashboard with:  python -m streamlit run app.py
"""
import argparse
import time

import pandas as pd

import config

import data
import engine
import players


def main():
    ap = argparse.ArgumentParser(description="Football match predictor")
    ap.add_argument("command", choices=["update", "backtest", "predict", "all", "daily"])
    ap.add_argument("--force", action="store_true", help="re-download every file")
    args = ap.parse_args()
    t0 = time.time()

    if args.command in ("update", "all", "daily"):
        matches, fixtures = data.update(force=args.force)
        players.update(matches, force=args.force)
    else:
        matches, fixtures = data.load()

    if args.command in ("backtest", "all"):
        print("Running walk-forward backtest ...")
        _, feats = engine.build_features(matches)
        s = engine.run_backtest(matches, feats)
        print("\n=== Backtest summary ===")
        print(f"Matches tested: {s['matches']:,}  seasons: {', '.join(s['seasons'])}")
        print(f"Learned blend weights (share given to the model, rest to the market): {s['blend_weights']}")
        print("Log loss (lower is better):   model only | blended | bookmakers")
        for g, name in (("1x2", "Match result"), ("ou25", "Over/under 2.5")):
            print(f"  {name:<26} {s[g + '_logloss_raw']:.4f}   | {s[g + '_logloss_blend']:.4f}  | {s[g + '_logloss_market']:.4f}")
        print(f"Cards MAE      model {s['cards_mae_model']:.3f}  vs league average {s['cards_mae_league_avg']:.3f}")
        clv = f"  avg CLV {s['avg_clv_pct']:+.2f}%" if s["avg_clv_pct"] is not None else ""
        print(f"Value bets at your settings: {s['bets']:,}  ROI {s['flat_roi_pct']:+.2f}%{clv}")
        print("\nTuning grid (sorted by closing line value; ROI range is a 95% interval):")
        t = pd.read_csv(config.BACKTEST_DIR / "tuning.csv").sort_values("clv_pct", ascending=False)
        for r in t.itertuples():
            print(f"  {r.probabilities:<20} edge>={r.min_edge_pct:>2}%  odds<={r.max_odds:<4} bets {r.bets:>5}  "
                  f"ROI {r.roi_pct:+6.1f}% ({r.roi_low:+.0f} to {r.roi_high:+.0f})  CLV {r.clv_pct:+.2f}%")
        if "best_setting" in s:
            b = s["best_setting"]
            print(f"\nBest closing line value with 150+ bets: {b['probabilities']}, min edge {b['min_edge_pct']}%, max odds {b['max_odds']}"
                  f" -> CLV {b['clv_pct']:+.2f}%. Positive CLV = a real edge; negative = none of these settings beat the market.")

    if args.command in ("predict", "all", "daily"):
        engine.train_and_predict(matches, fixtures)

    print(f"Done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
