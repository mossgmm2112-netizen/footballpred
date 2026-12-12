"""Settings for the football predictor. Edit this file to change leagues, seasons and betting rules."""
import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "football.db"
ARTIFACTS = DATA_DIR / "model.joblib"
PREDICTIONS_CSV = DATA_DIR / "predictions.csv"
BACKTEST_DIR = DATA_DIR / "backtest"
PAPER_TRADES_CSV = DATA_DIR / "paper_trades.csv"

# football-data.co.uk division codes -> display names.
# Referee names are only published for the English leagues (E0, E1, E2, E3, EC),
# so the referee features only do anything there.
LEAGUES = {
    "E0": "Premier League",
    "E1": "Championship",
    # "E2": "League One",
    # "E3": "League Two",
    # "SC0": "Scottish Premiership",
    # "D1": "Bundesliga", "SP1": "La Liga", "I1": "Serie A", "F1": "Ligue 1",
}

# Number of past seasons to download (the current season is always included).
HISTORY_SEASONS = 10


def current_season_start_year(today: date | None = None) -> int:
    today = today or date.today()
    return today.year if today.month >= 7 else today.year - 1


def season_codes(n: int = HISTORY_SEASONS, today: date | None = None) -> list[str]:
    """football-data.co.uk season codes, oldest first, e.g. ['1718', ..., '2627']."""
    end = current_season_start_year(today)
    return [f"{y % 100:02d}{(y + 1) % 100:02d}" for y in range(end - n + 1, end + 1)]


# ---- Player data ----
# Premier League players come from the official Fantasy Premier League feed (free, no key).
# Other leagues need a free API-Football key (dashboard.api-football.com, 100 requests/day).
# Either paste it here or set the API_FOOTBALL_KEY environment variable.
API_FOOTBALL_KEY = os.environ.get("API_FOOTBALL_KEY", "")
API_FOOTBALL_LEAGUE_IDS = {"E1": 40, "E2": 41, "E3": 42, "SC0": 179, "D1": 78, "SP1": 140, "I1": 135, "F1": 61}
PLAYERS_CSV = DATA_DIR / "players.csv"
PLAYER_REFRESH_HOURS = 20    # API-Football player pulls use ~35 requests per league, so once a day is plenty

# If a team name from FPL/API-Football doesn't match football-data.co.uk automatically, add it here.
TEAM_ALIASES = {
    "Man Utd": "Man United", "Manchester United": "Man United", "Manchester City": "Man City",
    "Spurs": "Tottenham", "Tottenham Hotspur": "Tottenham", "Nottingham Forest": "Nott'm Forest",
    "Wolverhampton Wanderers": "Wolves", "Newcastle United": "Newcastle", "West Ham United": "West Ham",
    "Brighton & Hove Albion": "Brighton", "Leeds United": "Leeds", "Leicester City": "Leicester",
    "Sheffield Utd": "Sheffield United", "Sheffield Wednesday": "Sheffield Weds", "Sheffield Wed": "Sheffield Weds",
    "West Bromwich Albion": "West Brom", "Queens Park Rangers": "QPR", "Preston North End": "Preston",
    "Blackburn Rovers": "Blackburn", "Bolton Wanderers": "Bolton", "Ipswich Town": "Ipswich",
    "Coventry City": "Coventry", "Norwich City": "Norwich", "Swansea City": "Swansea", "Cardiff City": "Cardiff",
    "Stoke City": "Stoke", "Hull City": "Hull", "Derby County": "Derby", "Luton Town": "Luton",
    "Oxford United": "Oxford", "Bristol City": "Bristol City", "Charlton Athletic": "Charlton",
    "Birmingham City": "Birmingham", "Wrexham AFC": "Wrexham", "Plymouth Argyle": "Plymouth",
}

# ---- Betting rules (also adjustable in the dashboard sidebar) ----
MIN_EDGE = 0.05          # only flag bets where model_prob * odds - 1 >= 5%
MAX_ODDS = 6.0           # ignore long shots; models are least reliable there
KELLY_FRACTION = 0.25    # quarter Kelly
MAX_STAKE_PCT = 0.05     # never stake more than 5% of bankroll on one bet

# ---- Model ----
RECENCY_HALF_LIFE_YEARS = 3   # a match 3 years old counts half as much in training as one played today
USE_MARKET_BLEND = True       # combine the model with the bookmakers' prices (weight learned by the backtest)

# ---- Backtest ----
BACKTEST_SEASONS = 4     # walk-forward over the last N seasons
MIN_PRIOR_GAMES = 3      # a match is used for training only if both teams have this many prior games
