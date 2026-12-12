# Football Predictor

Match predictions for the Premier League and Championship, with an Android app that updates its
predictions live during games.

```
model/      Python model: data download, features, training, backtest, dashboard (see model/README.md)
app/        Android app (web UI in app/www, wrapped with Capacitor)
.github/    Automation: refreshes predictions 3x a day and builds the app on every change
```

## How it works

1. **Predictions (GitHub Actions → `data` branch).** The *Update predictions* workflow downloads
   results, fixtures, odds and player stats, retrains the model, and publishes
   `app-data/predictions.json` to the `data` branch. It runs about 3 times a day, plus whenever `model/`
   changes. A backtest also runs every Monday, which re-learns how much to trust the model versus the bookmakers.
2. **The app** downloads that file and shows every upcoming match: win/draw/loss, expected goals, correct
   scores, over 2.5, BTTS, cards, referee, form, head to head, likely scorers and bookings, and value bets.
3. **Live** (needs a free API-Football key, entered in the app's Settings): during a match the app pulls the score,
   minute, possession, shots, xG, cards and events. It then recalculates the chances on the phone
   (`app/www/js/inplay.js`), starting from the pre-match expected goals and adjusting for:
   - time left, and the score (trailing teams push more)
   - red cards
   - chances created so far (xG, or shots on target when there's no xG), compared with what was expected
   - possession
   - momentum over the last ~15 minutes
   
   You get live win/draw/loss, next goal, over 2.5, BTTS, the expected final score, an "upper hand" gauge,
   a win-probability chart and a list of what's moving the prediction. A **demo live match** (Settings) lets you
   try this without a key.

## Install the app

1. On your phone, open the repo's **Releases** page and download the latest `FootballPredictor-x.y.z.apk`.
2. Open it. Android will ask you to allow installs from your browser/files app the first time.
3. Updates: **Settings → Check for updates** in the app (or the banner on the Matches tab). It finds the
   newest GitHub release through the GitHub API and downloads it, and you tap to install over the old version.

The APK is signed with a **test key** (`app/android/app/test-release.keystore`, password `footballpred`). It's committed
on purpose so every build can install over the previous one. Fine for personal use. Before publishing anywhere
(Play Store, sharing widely), switch to a private key stored as a GitHub secret.

## Keys

| Key | Where | What for |
|---|---|---|
| API-Football key (free, 100 calls/day) | App → Settings | Live scores and stats. Use **Test key** to check it. |
| `API_FOOTBALL_KEY` repo secret (optional) | GitHub → Settings → Secrets → Actions | Championship player stats in the predictions (~35 calls/day). |
| GitHub token (optional) | App → Settings | The **Run predictions now** button. Make a fine-grained token for this repo with *Actions: read and write*. |

Premier League player stats come from the free Fantasy Premier League feed, so they need no key.

The free API-Football plan allows 100 calls a day. Each refresh of an open live match uses 1 call (every 2 minutes by
default, so about 45 per match). The live list uses 1 call per refresh.

## Changing things

- **App:** edit files in `app/www/` and push. The *Build Android app* workflow makes a new release (`v1.0.<build>`) in
  about 5 minutes, and the app offers the update.
- **Model:** edit `model/` (e.g. `config.py` for leagues and betting rules) and push. Predictions are rebuilt automatically.
- **Try the app in a browser:** `cd app/www && python -m http.server 8600`, then open http://localhost:8600.
- **Desktop dashboard:** see `model/README.md`.

Predictions are probabilities, not certainties. The backtest shows how the model has done against the bookmakers.
Only bet what you can afford to lose.
