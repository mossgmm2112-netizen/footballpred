# Football Predictor

Downloads free match data from football-data.co.uk, builds form, Elo and referee features,
predicts results, goals and cards, compares them with the bookmakers' odds, and shows it all
in a dashboard in your browser.

## Setup (once)

1. Install Python 3.10 or newer from python.org (on Windows, tick "Add Python to PATH").
2. Open a terminal in this folder and run:

   ```
   pip install -r requirements.txt
   ```

## Use

```
python main.py all                 # first run: download ~10 seasons, backtest, predict (a minute or two)
python -m streamlit run app.py     # opens the dashboard at http://localhost:8501
```

On Windows you can just double-click **start_dashboard.bat** instead of the second command.

After that, run `python main.py daily` once a day, or press **Update data** at the top of the dashboard. Run `python main.py backtest` again every few weeks.
To schedule the daily update, point Windows Task Scheduler at `run_daily.bat`, or cron at `run_daily.sh`.

## What's in the dashboard

- **Matches:** a card for every upcoming game, grouped by day, with win/draw/loss chances, form, expected goals,
  over 2.5, expected cards, the referee and any value bet. Click a card to open its **match centre**:
  - *Overview:* over 2.5, BTTS and clean-sheet chances, a correct-score grid, model vs bookmakers, likely scorers
  - *Stats & form:* side-by-side comparison over the last 10 games, plus each team's last 8 results
  - *Players:* anytime scorer, assist and booking chances with fair odds, expected minutes and injuries
  - *Cards & referee:* card forecast and distribution (swap the referee to compare), the referee's record, likely bookings
  - *Head to head:* past meetings and their goals, BTTS and card stats
  - *Odds & value:* fair odds vs bookmaker, edge, suggested stake, and logging a paper trade
- **Value bets:** every current value bet, with links to the match.
- **Players:** season stats for every player, plus injuries and doubts.
- **Referees, Teams, Backtest, Paper trades:** as before.

Your betting settings (minimum edge, maximum odds, bankroll, Kelly fraction) are under **⚙️ Betting settings** and are remembered.

## Player data

- **Premier League:** loaded automatically from the official Fantasy Premier League feed. It's free, needs no key, and includes
  xG, xA and injury news.
- **Championship and other leagues:** get a free key at dashboard.api-football.com and paste it into `API_FOOTBALL_KEY`
  in `config.py`. One league uses about 35 of the 100 free daily requests, so it refreshes at most once a day and takes
  a few minutes. The free plan may not cover the current season. If it doesn't, the update prints the reason and
  carries on without it.
- If a team's players don't show up, its name differs between sources. The update prints any unmatched names; add them to
  `TEAM_ALIASES` in `config.py`.

Player chances work like this: each player's share of their team's attack (xG, goals, shots), adjusted for expected
minutes and availability, is applied to the team's predicted goals for that match. Booking chances use the player's
cards per 90, scaled by how card-heavy the match and referee are expected to be.

## How it works

- **data.py** downloads the results CSVs (with referee, shots, fouls, cards, odds) and the
  upcoming `fixtures.csv`, then stores them in `data/football.db` (SQLite).
- **features.py** goes through every match in date order and builds features using only earlier games:
  Elo ratings, recency-weighted form (goals, shots on target, corners, cards, fouls, points), home/away
  form, rest days, league scoring and card trends, and referee tendencies. Referee stats are measured
  relative to the league average and pulled toward average when a referee has few games.
- **players.py** downloads player stats and works out the player predictions.
- **app.py / ui.py** are the dashboard.
- **models.py** predicts home goals, away goals and total cards. Each is an average of a Poisson GLM and a
  LightGBM model. Goals become 1X2, over/under and BTTS probabilities through a Dixon-Coles score matrix.
  Cards use a negative binomial distribution for the over 3.5, 4.5 and 5.5 lines.
- **engine.py** runs the walk-forward backtest and the live predictions.

## Settings

Edit `config.py` to:
- **add leagues**: uncomment them in `LEAGUES`. Referee names only exist for the English leagues.
- change the number of seasons, minimum edge, maximum odds or Kelly fraction.

## Making it more accurate: blending and tuning

`python main.py backtest` now also:
- **learns how much to trust the model versus the bookmakers.** It combines the two, picking the weight that would
  have predicted past seasons best, using only earlier seasons each time. The dashboard and value bets use these
  blended probabilities. Set `USE_MARKET_BLEND = False` in `config.py` to use the model alone.
- **tests a grid of settings** (minimum edge 2–15%, maximum odds 3 or 6, blended or model only) and ranks them by
  closing line value. The table is on the Backtest page, with a button to copy the best setting into your
  betting settings.

Training also weights recent seasons more (`RECENCY_HALF_LIFE_YEARS`), and the features now include
longer-term form and the strength of recent opponents.

If the learned weight on the model is near 0%, the bookmakers' prices already contain everything the model knows.
Any remaining "value" then comes from one bookmaker's price being out of line with the sharpest market price.
That can be a real, if small, edge, but it isn't the model.

## Reading the results honestly

- Check the **Backtest** tab first. If the model's log loss is higher than the market's, the
  bookmakers are more accurate than the model on that market. That's normal for 1X2 in big leagues.
- The best evidence of a real edge is **positive closing line value**: consistently getting better
  odds than the price at kick-off.
- **Cards** are where referee data adds the most. The free data has no card odds, so compare the fair
  odds in the dashboard against your bookmaker's.
- The model doesn't know about injuries, suspensions, rotation or managers. When it disagrees a lot
  with the market, the market usually knows something. Check team news.
- Paper-trade for a while before using real money, and only bet what you can afford to lose.

## Ideas for next steps

- Add xG from Understat (`pip install soccerdata`) as extra team features.
- Add API-Football (free key, 100 requests/day) for lineups and injuries close to kick-off.
- Blend the model with the market price (e.g. 50/50) before calculating edges, which cuts false value bets.
