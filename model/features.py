"""Pre-match features: Elo, recent form, home/away form, referee tendencies, league trends.

Every feature for a match is computed only from matches played *before* it,
so the backtest can't accidentally peek at the future.
"""
from __future__ import annotations

import math
from collections import defaultdict, deque

import numpy as np
import pandas as pd

ELO_START = {"E0": 1550, "E1": 1450, "E2": 1350, "E3": 1250, "EC": 1150}
ELO_K = 20
ELO_HOME_ADV = 60
ELO_SEASON_REGRESS = 0.2   # pull 20% back toward the league baseline each new season

TEAM_STATS = ["gf", "ga", "sf", "sa", "stf", "sta", "cf", "ca", "cards_for", "cards_against",
              "fouls_for", "fouls_against", "pts"]


def _deque60():
    return deque(maxlen=60)


def _deque80():
    return deque(maxlen=80)


def _deque380():
    return deque(maxlen=380)


def _nan(x):
    return np.nan if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)


class FeatureBuilder:
    def __init__(self, ewm_span: int = 6, ref_prior_games: int = 8, history: int = 20, long_span: int = 20):
        self.alpha = 2 / (ewm_span + 1)
        self.alpha_long = 2 / (long_span + 1)
        self.ref_prior = ref_prior_games
        self.history = history
        self.elo: dict[str, float] = {}
        self.elo_season: dict[str, str] = {}
        self.team = defaultdict(_deque60)     # team -> recent matches from its perspective
        self.ref = defaultdict(_deque80)      # referee -> recent matches
        self.league = defaultdict(_deque380)  # div -> recent match totals

    # ---------- helpers ----------
    def _get_elo(self, team, div, season):
        base = ELO_START.get(div, 1450)
        if team not in self.elo:
            self.elo[team] = base
        elif season is not None and self.elo_season.get(team) != season:
            self.elo[team] = (1 - ELO_SEASON_REGRESS) * self.elo[team] + ELO_SEASON_REGRESS * base
        if season is not None:
            self.elo_season[team] = season
        return self.elo[team]

    def _ewm(self, rows, key, alpha=None, history=None):
        alpha = alpha or self.alpha
        vals = [r[key] for r in list(rows)[-(history or self.history):] if not math.isnan(r.get(key, np.nan))]
        if not vals:
            return np.nan
        w = np.array([(1 - alpha) ** i for i in range(len(vals) - 1, -1, -1)])
        return float(np.dot(w, vals) / w.sum())

    def _league_avg(self, div, key, default):
        vals = [r[key] for r in self.league[div] if not math.isnan(r[key])]
        return float(np.mean(vals)) if len(vals) >= 30 else default

    # ---------- features ----------
    def features_for(self, div, season, date, home, away, referee) -> dict:
        f = {}
        eh, ea = self._get_elo(home, div, season), self._get_elo(away, div, season)
        f["elo_home"], f["elo_away"], f["elo_diff"] = eh, ea, eh + ELO_HOME_ADV - ea

        for side, team, venue in (("h", home, "H"), ("a", away, "A")):
            rows = self.team[team]
            f[f"{side}_n_games"] = len(rows)
            for s in TEAM_STATS:
                f[f"{side}_{s}"] = self._ewm(rows, s)
            # longer-term form (steadier) and strength of recent opponents
            for s in ("gf", "ga", "stf", "sta", "pts"):
                f[f"{side}_{s}_long"] = self._ewm(rows, s, self.alpha_long, 40)
            f[f"{side}_opp_elo"] = self._ewm(rows, "opp_elo")
            last5 = list(rows)[-5:]
            f[f"{side}_last5_pts"] = sum(r["pts"] for r in last5) if last5 else np.nan
            ven = [r for r in rows if r["venue"] == venue]
            f[f"{side}_venue_gf"] = self._ewm(ven, "gf")
            f[f"{side}_venue_ga"] = self._ewm(ven, "ga")
            f[f"{side}_venue_last5_pts"] = sum(r["pts"] for r in ven[-5:]) if ven else np.nan
            f[f"{side}_rest_days"] = min((date - rows[-1]["date"]).days, 21) if rows else np.nan

        lg_goals = self._league_avg(div, "goals", 2.7)
        lg_cards = self._league_avg(div, "cards", 3.8)
        lg_fouls = self._league_avg(div, "fouls", 21.0)
        lg_home = self._league_avg(div, "home_win", 0.44)
        f["league_goals_avg"], f["league_cards_avg"], f["league_fouls_avg"] = lg_goals, lg_cards, lg_fouls

        # Referee: ratio to league average at the time, shrunk toward 1.0 when few games.
        refs = [r for r in self.ref[referee]] if referee else []
        k = self.ref_prior
        card_r = [r["card_ratio"] for r in refs if not math.isnan(r["card_ratio"])]
        foul_r = [r["foul_ratio"] for r in refs if not math.isnan(r["foul_ratio"])]
        hw = [r["home_win"] for r in refs]
        f["ref_games"] = len(refs)
        f["ref_card_ratio"] = (sum(card_r) + k) / (len(card_r) + k)
        f["ref_foul_ratio"] = (sum(foul_r) + k) / (len(foul_r) + k)
        f["ref_home_win"] = (sum(hw) + k * lg_home) / (len(hw) + k)
        f["ref_exp_cards"] = f["ref_card_ratio"] * lg_cards
        return f

    def update(self, m) -> None:
        """Feed a played match (row with div, season, date, home, away, referee and stats)."""
        div, season = m["div"], m["season"]
        hg, ag = float(m["fthg"]), float(m["ftag"])
        g = lambda k: _nan(m.get(k))
        hy, ay, hr, ar = g("hy"), g("ay"), g("hr"), g("ar")
        h_cards, a_cards = hy + hr, ay + ar
        total_cards = h_cards + a_cards
        total_fouls = g("hf") + g("af")

        # Elo
        eh, ea = self._get_elo(m["home"], div, season), self._get_elo(m["away"], div, season)
        exp_h = 1 / (1 + 10 ** ((ea - eh - ELO_HOME_ADV) / 400))
        res = 1.0 if hg > ag else 0.5 if hg == ag else 0.0
        gd = abs(hg - ag)
        mult = 1 if gd <= 1 else 1.5 if gd == 2 else (11 + gd) / 8
        delta = ELO_K * mult * (res - exp_h)
        self.elo[m["home"]] = eh + delta
        self.elo[m["away"]] = ea - delta

        # Team histories
        for team, opp, opp_elo, venue, gf, ga, sf, sa, stf, sta, cf, ca, crf, cra, ff, fa in (
            (m["home"], m["away"], ea, "H", hg, ag, g("hs"), g("as_"), g("hst"), g("ast"), g("hc"), g("ac"), h_cards, a_cards, g("hf"), g("af")),
            (m["away"], m["home"], eh, "A", ag, hg, g("as_"), g("hs"), g("ast"), g("hst"), g("ac"), g("hc"), a_cards, h_cards, g("af"), g("hf")),
        ):
            pts = 3 if gf > ga else 1 if gf == ga else 0
            self.team[team].append(dict(
                date=m["date"], div=div, opp=opp, opp_elo=opp_elo, venue=venue, gf=gf, ga=ga, sf=sf, sa=sa, stf=stf, sta=sta,
                cf=cf, ca=ca, cards_for=crf, cards_against=cra, fouls_for=ff, fouls_against=fa, pts=pts,
                result="W" if pts == 3 else "D" if pts == 1 else "L", referee=m.get("referee")))

        # Referee history (relative to the league average *before* this match)
        ref = m.get("referee")
        if ref:
            lg_cards = self._league_avg(div, "cards", 3.8)
            lg_fouls = self._league_avg(div, "fouls", 21.0)
            self.ref[ref].append(dict(
                date=m["date"], div=div, home=m["home"], away=m["away"], score=f"{int(hg)}-{int(ag)}",
                cards=total_cards, fouls=total_fouls, home_win=1.0 if hg > ag else 0.0,
                red=hr + ar, card_ratio=total_cards / lg_cards if lg_cards else np.nan,
                foul_ratio=total_fouls / lg_fouls if lg_fouls else np.nan))

        self.league[div].append(dict(goals=hg + ag, cards=total_cards, fouls=total_fouls,
                                     home_win=1.0 if hg > ag else 0.0))

    def process(self, matches: pd.DataFrame) -> pd.DataFrame:
        """Pre-match features for every row of `matches` (must be sorted by date). Updates state as it goes."""
        rows = []
        for m in matches.to_dict("records"):
            ref = m.get("referee") if isinstance(m.get("referee"), str) else None
            rows.append(self.features_for(m["div"], m["season"], m["date"], m["home"], m["away"], ref))
            m["referee"] = ref
            self.update(m)
        return pd.DataFrame(rows, index=matches.index)

    # ---------- for the dashboard ----------
    def recent(self, team: str, n: int = 6) -> list[dict]:
        return list(self.team.get(team, []))[-n:][::-1]

    def form_string(self, team: str, n: int = 5) -> str:
        return "".join(r["result"] for r in list(self.team.get(team, []))[-n:])

    def ref_table(self) -> pd.DataFrame:
        out = []
        for name, rows in self.ref.items():
            rows = list(rows)
            if not rows:
                continue
            k = self.ref_prior
            cr = [r["card_ratio"] for r in rows if not math.isnan(r["card_ratio"])]
            out.append(dict(
                referee=name, league=rows[-1]["div"], games=len(rows),
                cards_per_game=np.nanmean([r["cards"] for r in rows]),
                fouls_per_game=np.nanmean([r["fouls"] for r in rows]),
                reds_per_game=np.nanmean([r["red"] for r in rows]),
                home_win_pct=100 * np.mean([r["home_win"] for r in rows]),
                card_index=100 * (sum(cr) + k) / (len(cr) + k),
                last_game=rows[-1]["date"]))
        return pd.DataFrame(out)
