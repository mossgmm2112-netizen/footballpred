"""Download football-data.co.uk CSVs, clean them and store them in SQLite."""
from __future__ import annotations

import io
import sqlite3
import time

import numpy as np
import pandas as pd
import requests

import config

RESULTS_URL = "https://www.football-data.co.uk/mmz4281/{season}/{div}.csv"
FIXTURES_URL = "https://www.football-data.co.uk/fixtures.csv"

# Odds column preferences (first available column per row wins).
# "bet"  = what a typical UK bookmaker offers (what you'd actually bet at)
# "mkt"  = sharpest pre-match price, used as the market's probability
# "close"= closing price, used to measure closing line value (CLV)
ODDS_SOURCES = {
    "bet_h": ["B365H", "AvgH", "BbAvH"], "bet_d": ["B365D", "AvgD", "BbAvD"], "bet_a": ["B365A", "AvgA", "BbAvA"],
    "mkt_h": ["PSH", "AvgH", "BbAvH", "B365H"], "mkt_d": ["PSD", "AvgD", "BbAvD", "B365D"], "mkt_a": ["PSA", "AvgA", "BbAvA", "B365A"],
    "close_h": ["PSCH", "AvgCH", "B365CH"], "close_d": ["PSCD", "AvgCD", "B365CD"], "close_a": ["PSCA", "AvgCA", "B365CA"],
    "bet_o25": ["B365>2.5", "Avg>2.5", "BbAv>2.5"], "bet_u25": ["B365<2.5", "Avg<2.5", "BbAv<2.5"],
    "mkt_o25": ["P>2.5", "Avg>2.5", "BbAv>2.5", "B365>2.5"], "mkt_u25": ["P<2.5", "Avg<2.5", "BbAv<2.5", "B365<2.5"],
    "close_o25": ["PC>2.5", "AvgC>2.5", "B365C>2.5"], "close_u25": ["PC<2.5", "AvgC<2.5", "B365C<2.5"],
}

STAT_COLS = {
    "fthg": "FTHG", "ftag": "FTAG", "hthg": "HTHG", "htag": "HTAG",
    "hs": "HS", "as_": "AS", "hst": "HST", "ast": "AST", "hf": "HF", "af": "AF",
    "hc": "HC", "ac": "AC", "hy": "HY", "ay": "AY", "hr": "HR", "ar": "AR",
}


def _fetch(url: str, dest, max_age_hours: float | None) -> bool:
    """Download url to dest unless a fresh-enough cached copy exists. Returns True if a file is available."""
    if dest.exists() and max_age_hours is not None:
        if (time.time() - dest.stat().st_mtime) / 3600 < max_age_hours:
            return True
    print(f"Downloading {url} ...")
    try:
        r = requests.get(url, timeout=30, headers={"User-Agent": "football-predictor/1.0"})
        r.raise_for_status()
        if len(r.content) < 50:
            raise ValueError("empty file")
        dest.write_bytes(r.content)
        return True
    except Exception as e:  # network down, file not published yet, ...
        if dest.exists():
            print(f"  ! could not refresh {url} ({e}); using cached copy")
            return True
        print(f"  ! could not download {url} ({e})")
        return False


def _read_csv(path) -> pd.DataFrame:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    df = pd.read_csv(io.StringIO(text), on_bad_lines="skip", low_memory=False)
    df.columns = [str(c).strip().lstrip("﻿").replace("ï»¿", "") for c in df.columns]
    df = df.dropna(axis=1, how="all")
    if "HomeTeam" not in df.columns and "Home" in df.columns:
        df = df.rename(columns={"Home": "HomeTeam", "Away": "AwayTeam"})
    return df.dropna(subset=["HomeTeam", "AwayTeam"])


def _first_available(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    out = pd.Series(np.nan, index=df.index, dtype=float)
    for c in cols:
        if c in df.columns:
            out = out.fillna(pd.to_numeric(df[c], errors="coerce"))
    return out


def clean_name(s) -> str | None:
    if pd.isna(s):
        return None
    s = " ".join(str(s).split())
    return s or None


def standardise(df: pd.DataFrame, div: str, season: str | None) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["div"] = df["Div"] if "Div" in df.columns else div
    out["season"] = season
    out["date"] = pd.to_datetime(df["Date"], dayfirst=True, format="mixed", errors="coerce")
    out["time"] = df["Time"] if "Time" in df.columns else None
    out["home"] = df["HomeTeam"].map(clean_name)
    out["away"] = df["AwayTeam"].map(clean_name)
    out["referee"] = df["Referee"].map(clean_name) if "Referee" in df.columns else None
    for new, old in STAT_COLS.items():
        out[new] = pd.to_numeric(df[old], errors="coerce") if old in df.columns else np.nan
    for new, cols in ODDS_SOURCES.items():
        out[new] = _first_available(df, cols)
    return out.dropna(subset=["date", "home", "away"])


def download_all(force: bool = False) -> pd.DataFrame:
    config.RAW_DIR.mkdir(parents=True, exist_ok=True)
    seasons = config.season_codes()
    frames = []
    for div in config.LEAGUES:
        for i, season in enumerate(seasons):
            dest = config.RAW_DIR / f"{div}_{season}.csv"
            is_current = i == len(seasons) - 1
            # Past seasons never change; the current one is refreshed every 6 hours.
            max_age = 0 if force else (6 if is_current else None)
            if max_age is None and dest.exists():
                ok = True
            else:
                ok = _fetch(RESULTS_URL.format(season=season, div=div), dest, max_age)
            if ok:
                frames.append(standardise(_read_csv(dest), div, season))
    if not frames:
        raise SystemExit("No data available. Check your internet connection.")
    m = pd.concat(frames, ignore_index=True)
    m = m.dropna(subset=["fthg", "ftag"])  # only played matches
    m = m.drop_duplicates(subset=["div", "date", "home", "away"]).sort_values(["date", "time", "div"], na_position="first")
    m["cards"] = m[["hy", "ay", "hr", "ar"]].sum(axis=1, min_count=4)
    return m.reset_index(drop=True)


def download_fixtures(matches: pd.DataFrame, force: bool = False) -> pd.DataFrame:
    dest = config.RAW_DIR / "fixtures.csv"
    if not _fetch(FIXTURES_URL, dest, 0 if force else 3):
        return pd.DataFrame()
    raw = _read_csv(dest)
    raw = raw[raw["Div"].isin(config.LEAGUES)]
    f = standardise(raw, "", None)
    f["season"] = config.season_codes()[-1]
    # drop anything already played or in the past
    played = set(zip(matches["date"], matches["home"], matches["away"]))
    f = f[[(d, h, a) not in played for d, h, a in zip(f["date"], f["home"], f["away"])]]
    # football-data.co.uk keeps a game in fixtures.csv until its result is published, so drop past dates
    f = f[f["date"] >= pd.Timestamp.today().normalize()]
    return f.sort_values(["date", "time"]).reset_index(drop=True)


def save(matches: pd.DataFrame, fixtures: pd.DataFrame) -> None:
    with sqlite3.connect(config.DB_PATH) as con:
        matches.to_sql("matches", con, if_exists="replace", index=False)
        fixtures.to_sql("fixtures", con, if_exists="replace", index=False)


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    with sqlite3.connect(config.DB_PATH) as con:
        m = pd.read_sql("select * from matches", con, parse_dates=["date"])
        try:
            f = pd.read_sql("select * from fixtures", con, parse_dates=["date"])
        except Exception:
            f = pd.DataFrame()
    return m, f


def update(force: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    config.DATA_DIR.mkdir(exist_ok=True)
    m = download_all(force)
    f = download_fixtures(m, force)
    save(m, f)
    print(f"Stored {len(m):,} matches and {len(f)} upcoming fixtures in {config.DB_PATH.name}")
    return m, f
