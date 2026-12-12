"""Player stats and per-match player predictions.

Sources
- Premier League: official Fantasy Premier League feed (free, no key). Has xG, xA, minutes, cards,
  injury status and news.
- Other leagues: API-Football (free key). Has goals, assists, shots, minutes, cards. No xG, so
  shots are used as a stand-in.

Predictions for one match
- Expected minutes = season minutes per team game, times the chance they're available.
- Goal and assist chances come from the player's share of their team's attacking output, applied to
  the team's predicted goals for *this* match. So a striker scores more often against weak defences.
- Card chance = the player's cards per 90 (pulled toward a position average when minutes are low),
  scaled by how card-heavy this match and referee are expected to be.
"""
from __future__ import annotations

import difflib
import json
import math
import time

import numpy as np
import pandas as pd
import requests

import config

FPL_URL = "https://fantasy.premierleague.com/api/bootstrap-static/"
APIF_URL = "https://v3.football.api-sports.io/players"
POS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
APIF_POS = {"Goalkeeper": "GK", "Defender": "DEF", "Midfielder": "MID", "Attacker": "FWD"}

# Position priors (per 90) used to steady players with few minutes
PRIOR_XG = {"GK": 0.0, "DEF": 0.05, "MID": 0.15, "FWD": 0.35}
PRIOR_XA = {"GK": 0.01, "DEF": 0.06, "MID": 0.12, "FWD": 0.12}
PRIOR_CARDS = {"GK": 0.06, "DEF": 0.20, "MID": 0.20, "FWD": 0.13}
PRIOR_MIN = 450  # minutes of "average player" blended in


def map_team(name: str, known: list[str]) -> str:
    name = config.TEAM_ALIASES.get(name, name)
    if name in known or not known:
        return name
    match = difflib.get_close_matches(name, known, n=1, cutoff=0.55)
    return match[0] if match else name


# ------------------------------------------------------------------ parsing
def parse_fpl(js: dict, known_teams: list[str]) -> pd.DataFrame:
    teams = {t["id"]: map_team(t["name"], known_teams) for t in js["teams"]}
    rows = []
    for e in js["elements"]:
        status = e.get("status", "a")
        chance = e.get("chance_of_playing_next_round")
        if chance is None:
            chance = {"a": 100, "d": 50}.get(status, 0)
        rows.append(dict(
            div="E0", team=teams.get(e["team"]), player=e.get("web_name"), full_name=f"{e.get('first_name', '')} {e.get('second_name', '')}".strip(),
            pos=POS.get(e.get("element_type"), "MID"), minutes=e.get("minutes", 0), starts=e.get("starts", np.nan),
            goals=e.get("goals_scored", 0), assists=e.get("assists", 0),
            xg=float(e.get("expected_goals") or 0), xa=float(e.get("expected_assists") or 0),
            shots=np.nan, shots_on=np.nan, yellow=e.get("yellow_cards", 0), red=e.get("red_cards", 0),
            status=status, chance=chance, news=e.get("news") or "",
            pens=(e.get("penalties_order") == 1), source="FPL"))
    return pd.DataFrame(rows)


def parse_apif(items: list[dict], div: str, known_teams: list[str]) -> pd.DataFrame:
    rows = []
    for it in items:
        p = it.get("player", {})
        for s in it.get("statistics", []):
            g = s.get("games", {}) or {}
            mins = g.get("minutes") or 0
            if not mins:
                continue
            injured = bool(p.get("injured"))
            rows.append(dict(
                div=div, team=map_team(s.get("team", {}).get("name", ""), known_teams), player=p.get("name"),
                full_name=f"{p.get('firstname', '')} {p.get('lastname', '')}".strip(),
                pos=APIF_POS.get(g.get("position"), "MID"), minutes=mins, starts=g.get("lineups") or np.nan,
                goals=(s.get("goals") or {}).get("total") or 0, assists=(s.get("goals") or {}).get("assists") or 0,
                xg=np.nan, xa=np.nan, shots=(s.get("shots") or {}).get("total") or 0, shots_on=(s.get("shots") or {}).get("on") or 0,
                yellow=(s.get("cards") or {}).get("yellow") or 0, red=(s.get("cards") or {}).get("red") or 0,
                status="i" if injured else "a", chance=0 if injured else 100, news="Injured" if injured else "",
                pens=False, source="API-Football"))
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # merge duplicate rows for the same player and team
    return df.groupby(["div", "team", "player"], as_index=False).agg(
        {**{c: "first" for c in df.columns if c not in ("div", "team", "player")},
         **{c: "sum" for c in ("minutes", "goals", "assists", "shots", "shots_on", "yellow", "red")}})


# ------------------------------------------------------------------ fetching
def fetch_fpl() -> dict:
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
               "Accept": "application/json"}
    for attempt in range(2):
        try:
            r = requests.get(FPL_URL, timeout=30, headers=headers)
            r.raise_for_status()
            return r.json()
        except Exception:
            if attempt == 1:
                raise
            time.sleep(3)


def fetch_apif(league_id: int, season: int) -> list[dict]:
    headers = {"x-apisports-key": config.API_FOOTBALL_KEY}
    items, page, total = [], 1, 1
    while page <= total:
        r = requests.get(APIF_URL, headers=headers, params={"league": league_id, "season": season, "page": page}, timeout=30)
        r.raise_for_status()
        js = r.json()
        errs = js.get("errors")
        if errs:
            raise RuntimeError(json.dumps(errs))
        items += js.get("response", [])
        total = (js.get("paging") or {}).get("total", 1)
        print(f"    page {page}/{total}")
        page += 1
        if page <= total:
            time.sleep(6.5)  # free plan: 10 requests per minute
    return items


STATUS_FILE = config.DATA_DIR / "players_status.json"


def read_status() -> dict:
    try:
        return json.loads(STATUS_FILE.read_text())
    except Exception:
        return {}


def update(matches: pd.DataFrame, force: bool = False) -> pd.DataFrame:
    """Refresh player stats for every configured league that has a source. Keeps old data on failure."""
    status = {"updated": time.strftime("%Y-%m-%d %H:%M")}
    old = pd.read_csv(config.PLAYERS_CSV) if config.PLAYERS_CSV.exists() else pd.DataFrame()
    fresh = config.PLAYERS_CSV.exists() and (time.time() - config.PLAYERS_CSV.stat().st_mtime) / 3600 < config.PLAYER_REFRESH_HOURS
    season = matches["season"].max()
    frames = []
    for div in config.LEAGUES:
        known = sorted(set(matches.loc[(matches["div"] == div) & (matches["season"] == season), "home"]))
        try:
            if div == "E0":
                print("Downloading Premier League player stats (FPL) ...")
                df = parse_fpl(fetch_fpl(), known)
                frames.append(df)
                status[div] = f"ok: {len(df)} players"
                continue
            if div not in config.API_FOOTBALL_LEAGUE_IDS:
                status[div] = "error: no free player source for this league"
                continue
            if not config.API_FOOTBALL_KEY:
                status[div] = "error: no API-Football key in config.py"
                continue
            if fresh and not force and not old.empty and (old["div"] == div).any():
                frames.append(old[old["div"] == div])
                continue
            print(f"Downloading {config.LEAGUES[div]} player stats (API-Football, takes a few minutes) ...")
            items = fetch_apif(config.API_FOOTBALL_LEAGUE_IDS[div], config.current_season_start_year())
            df = parse_apif(items, div, known)
            frames.append(df)
            status[div] = f"ok: {len(df)} players"
        except Exception as e:
            print(f"  ! player stats for {div} failed: {e}")
            status[div] = f"error: {e}"
            if not old.empty and (old["div"] == div).any():
                frames.append(old[old["div"] == div])
    if not config.API_FOOTBALL_KEY and any(d != "E0" for d in config.LEAGUES):
        print("  (No API-Football key set, so only Premier League players are included. See config.py.)")
    config.DATA_DIR.mkdir(exist_ok=True)
    if not frames:
        STATUS_FILE.write_text(json.dumps(status))
        return old
    df = pd.concat(frames, ignore_index=True)
    unmatched = sorted(set(df["team"]) - set(matches["home"]))
    if unmatched:
        print(f"  ! teams not matched to results data (add to TEAM_ALIASES in config.py): {', '.join(unmatched)}")
        status["unmatched"] = unmatched
    STATUS_FILE.write_text(json.dumps(status))
    df.to_csv(config.PLAYERS_CSV, index=False)
    print(f"Stored stats for {len(df):,} players")
    return df


# ------------------------------------------------------------------ predictions
def _rate(value, minutes, prior, prior_min=PRIOR_MIN):
    return (value + prior * prior_min / 90) / ((minutes + prior_min) / 90)


def team_player_predictions(players: pd.DataFrame, team: str, team_games: int, team_xg: float,
                            card_factor: float) -> tuple[pd.DataFrame, float]:
    """Predictions for one team's players in one match.

    team_xg     : model's expected goals for this team in this match
    card_factor : expected cards in this match / league average (includes the referee effect)
    Returns (table, share of the team's season attacking output that is unavailable).
    """
    p = players[players["team"] == team].copy()
    if p.empty or team_games <= 0:
        return pd.DataFrame(), 0.0
    p["min_per_game"] = (p["minutes"] / team_games).clip(upper=90)
    p["avail"] = p["chance"].fillna(100) / 100
    p["exp_min"] = p["min_per_game"] * p["avail"]

    has_xg = p["xg"].notna() & (p["source"] == "FPL")
    att_xg = np.where(has_xg, 0.7 * p["xg"].fillna(0) + 0.3 * p["goals"], 0.5 * p["goals"] + 0.5 * 0.1 * p["shots"].fillna(0))
    att_xa = np.where(has_xg, 0.7 * p["xa"].fillna(0) + 0.3 * p["assists"], p["assists"])
    pos = p["pos"]
    p["xg90"] = [_rate(v, m, PRIOR_XG[q]) for v, m, q in zip(att_xg, p["minutes"], pos)]
    p["xa90"] = [_rate(v, m, PRIOR_XA[q]) for v, m, q in zip(att_xa, p["minutes"], pos)]
    p["cards90"] = [_rate(y + r, m, PRIOR_CARDS[q]) for y, r, m, q in zip(p["yellow"], p["red"], p["minutes"], pos)]

    full = (p["xg90"] * p["min_per_game"] / 90).sum()
    avail = (p["xg90"] * p["exp_min"] / 90).sum()
    missing = 1 - avail / full if full > 0 else 0.0

    # Shares of the team's goals/assists in this match (own goals ~3% of goals)
    gw = p["xg90"] * p["exp_min"] / 90
    aw = p["xa90"] * p["exp_min"] / 90
    lam_g = team_xg * 0.97 * gw / gw.sum() if gw.sum() > 0 else 0 * gw
    lam_a = team_xg * 0.75 * aw / aw.sum() if aw.sum() > 0 else 0 * aw
    lam_c = p["cards90"] * p["exp_min"] / 90 * card_factor
    p["p_score"] = 1 - np.exp(-lam_g)
    p["p_assist"] = 1 - np.exp(-lam_a)
    p["p_card"] = 1 - np.exp(-lam_c)
    p["p_ga"] = 1 - np.exp(-(lam_g + lam_a))
    p = p[(p["exp_min"] >= 5) | (p["avail"] < 1) & (p["min_per_game"] >= 20)]
    return p.sort_values("p_score", ascending=False), float(missing)


def p_to_odds(p):
    return np.where(p > 0.001, 1 / np.clip(p, 1e-9, None), np.nan)


def status_label(row) -> str:
    s, c = row["status"], row["chance"]
    if s == "a" and (pd.isna(c) or c >= 100):
        return ""
    if s in ("i",):
        return "🚑 Injured"
    if s == "s":
        return "🟥 Suspended"
    if s == "u":
        return "⛔ Unavailable"
    if s == "n":
        return "⛔ Not eligible"
    return f"⚠️ {int(c)}%" if pd.notna(c) else "⚠️ Doubt"
