"""Dashboard.  Run with:  python -m streamlit run app.py"""
from __future__ import annotations

import json
from datetime import datetime
from urllib.parse import unquote

import altair as alt
import joblib
import numpy as np
import pandas as pd
import streamlit as st
from scipy.stats import nbinom

import config
import data
import engine
import players as pl
import ui
from models import CARD_LINES, score_matrix

st.set_page_config(page_title="Football Predictor", page_icon="⚽", layout="wide", initial_sidebar_state="collapsed")
st.markdown(ui.CSS, unsafe_allow_html=True)


# ================================================================== data loading
def _mtime(p):
    return p.stat().st_mtime if p.exists() else 0


@st.cache_resource
def load_artifacts(_mt):
    return joblib.load(config.ARTIFACTS) if config.ARTIFACTS.exists() else None


@st.cache_data
def load_csv(path, _mt, dates=("date",)):
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    for c in dates:
        if c in df:
            df[c] = pd.to_datetime(df[c])
    return df


@st.cache_data
def load_matches(_mt):
    return data.load()[0] if config.DB_PATH.exists() else pd.DataFrame()


art = load_artifacts(_mtime(config.ARTIFACTS))
preds_all = load_csv(config.PREDICTIONS_CSV, _mtime(config.PREDICTIONS_CSV))
matches = load_matches(_mtime(config.DB_PATH))
players_df = load_csv(config.PLAYERS_CSV, _mtime(config.PLAYERS_CSV), dates=())
if not players_df.empty:
    players_df["news"] = players_df["news"].fillna("").astype(str)

# ================================================================== settings (remembered between visits)
SETTINGS_FILE = config.DATA_DIR / "settings.json"
DEFAULTS = dict(min_edge=config.MIN_EDGE, max_odds=config.MAX_ODDS, bankroll=500.0, kelly=config.KELLY_FRACTION)


def load_settings() -> dict:
    s = dict(DEFAULTS)
    try:
        s.update(json.loads(SETTINGS_FILE.read_text()))
    except Exception:
        pass
    return s


S = load_settings()


def save_settings():
    new = {k: st.session_state[f"set_{k}"] for k in DEFAULTS if f"set_{k}" in st.session_state}
    S.update(new)
    try:
        SETTINGS_FILE.write_text(json.dumps(S))
    except Exception:
        pass


def run_update():
    with st.spinner("Downloading results, fixtures and player stats, then retraining. This takes a minute or two..."):
        m, f = data.update()
        pl.update(m)
        engine.train_and_predict(m, f)
    st.cache_data.clear()
    st.cache_resource.clear()
    st.rerun()


def header(title: str, subtitle: str | None = None):
    c1, c2, c3 = st.columns([6, 1.4, 1.6], vertical_alignment="center")
    with c1:
        st.markdown(f'<div class="brand">⚽ Football<span>Predictor</span></div>', unsafe_allow_html=True)
    with c2:
        with st.popover("⚙️ Betting settings", use_container_width=True):
            st.slider("Minimum edge for a value bet", 0.0, 0.25, float(S["min_edge"]), 0.01, key="set_min_edge", on_change=save_settings)
            st.slider("Maximum odds", 1.5, 15.0, float(S["max_odds"]), 0.5, key="set_max_odds", on_change=save_settings)
            st.number_input("Bankroll (£)", 10.0, 1_000_000.0, float(S["bankroll"]), 50.0, key="set_bankroll", on_change=save_settings)
            st.slider("Kelly fraction", 0.05, 1.0, float(S["kelly"]), 0.05, key="set_kelly", on_change=save_settings,
                      help="0.25 = quarter Kelly. Lower is safer.")
    with c3:
        if st.button("🔄 Update data", use_container_width=True, help="Download the latest results, fixtures and player stats, then retrain"):
            run_update()
    st.markdown(f"## {title}")
    if subtitle:
        st.markdown(f'<div class="note" style="margin-top:-10px;margin-bottom:10px">{subtitle}</div>', unsafe_allow_html=True)


if art is None:
    header("Welcome")
    st.info("No model yet. Click **Update data** above, or run `python main.py all` in the project folder.")
    st.stop()

model, fb = art["model"], art["builder"]
season_now = matches["season"].max()


# ================================================================== helpers
def upcoming() -> pd.DataFrame:
    """Fixtures that haven't finished: hide anything more than 2 hours past kick-off."""
    if preds_all.empty:
        return preds_all
    p = preds_all.copy()
    t = pd.to_datetime(p["time"].fillna("23:59"), format="%H:%M", errors="coerce")
    p["ko"] = p["date"] + pd.to_timedelta(t.dt.hour.fillna(23), unit="h") + pd.to_timedelta(t.dt.minute.fillna(59), unit="m")
    now = pd.Timestamp.now()
    p = p[p["ko"] + pd.Timedelta(hours=2) >= now]
    p["started"] = p["ko"] <= now
    p["league_name"] = p["div"].map(config.LEAGUES).fillna(p["div"])
    p["key"] = [ui.match_key(r) for r in p.to_dict("records")]
    return p.sort_values(["ko", "div"]).reset_index(drop=True)


def value_map(df: pd.DataFrame) -> dict:
    c = engine.bet_candidates(df, S["min_edge"], S["max_odds"])
    if c.empty:
        return {}
    best = c.sort_values("edge", ascending=False).drop_duplicates(["div", "date", "home", "away"])
    return {ui.match_key(r): f"{r['selection']} @ {r['odds']:.2f}" for r in best.to_dict("records")}


def team_games(team: str) -> int:
    m = matches[matches["season"] == season_now]
    return int(((m["home"] == team) | (m["away"] == team)).sum())


def day_label(d) -> str:
    today = pd.Timestamp.today().normalize()
    if d == today:
        return "Today"
    if d == today + pd.Timedelta(days=1):
        return "Tomorrow"
    return f"{d:%A %d %B}"


PCT_COL = lambda title, help=None: st.column_config.ProgressColumn(title, format="%.0f%%", min_value=0, max_value=100, help=help)


# ================================================================== pages
def page_matches():
    key = st.query_params.get("match")
    if key:
        match_centre(unquote(key))
        return
    header("Upcoming matches", "Click any match for the full match centre: stats, form, players, referee and value.")
    up = upcoming()
    if up.empty:
        st.info("No upcoming fixtures. football-data.co.uk usually publishes them a few days before each round. Try **Update data**.")
        return
    c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
    with c1:
        leagues = st.pills("League", list(config.LEAGUES), selection_mode="multi", default=list(config.LEAGUES),
                           format_func=lambda d: config.LEAGUES[d]) or list(config.LEAGUES)
    with c2:
        q = st.text_input("Search team", placeholder="e.g. Liverpool", label_visibility="collapsed")
    up = up[up["div"].isin(leagues)]
    if q:
        up = up[up["home"].str.contains(q, case=False) | up["away"].str.contains(q, case=False)]
    vm = value_map(up)
    only_value = st.toggle("Only show matches with a value bet", value=False)
    if only_value:
        up = up[up["key"].isin(vm)]
    for d, grp in up.groupby(up["date"].dt.normalize(), sort=True):
        st.markdown(f'<div class="day">{day_label(d)} · {len(grp)} match{"es" if len(grp) != 1 else ""}</div>', unsafe_allow_html=True)
        rows = grp.to_dict("records")
        for i in range(0, len(rows), 3):
            cols = st.columns(3)
            for col, r in zip(cols, rows[i:i + 3]):
                with col:
                    st.markdown(ui.match_card(r, vm.get(r["key"]), r["started"]), unsafe_allow_html=True)


def match_centre(key: str):
    up = upcoming()
    hit = up[up["key"] == key]
    if st.button("← All matches"):
        st.query_params.clear()
        st.rerun()
    if hit.empty:
        st.warning("That match isn't in the upcoming list any more (it may have finished).")
        return
    r = hit.iloc[0]
    ref = r["referee"] if isinstance(r["referee"], str) else None
    F = pd.DataFrame([fb.features_for(r["div"], r["season"], r["date"], r["home"], r["away"], ref)])
    M = score_matrix(r["xg_home"], r["xg_away"], model.rho)
    top = model.top_scores(r["xg_home"], r["xg_away"], 1)[0]
    vm = value_map(hit)

    # ---------------- hero
    meta = " · ".join(x for x in [r["league_name"], f"{r['date']:%a %d %b}", r["time"] if isinstance(r["time"], str) else None,
                                   f"Referee {ref}" if ref else "Referee TBC"] if x)
    market = (f'Bookmakers (margin removed): {ui.pct(r["mp_home"])} · {ui.pct(r["mp_draw"])} · {ui.pct(r["mp_away"])}'
              if pd.notna(r.get("mp_home")) else "No bookmaker odds yet")
    hero = (f'<div class="hero"><div class="hero-meta">{ui.esc(meta)}</div><div class="hero-grid">'
            f'<div class="hero-team"><div class="name">{ui.esc(r["home"])}</div><div class="sub">Elo {r["elo_home"]:.0f} {ui.dots(r["form_home"])}</div></div>'
            f'<div class="hero-mid"><div class="xg">{r["xg_home"]:.2f} – {r["xg_away"]:.2f}</div><div class="lbl">expected goals</div>'
            f'<div class="ms">Most likely {top[0]} ({100 * top[1]:.0f}%)</div></div>'
            f'<div class="hero-team right"><div class="name">{ui.esc(r["away"])}</div><div class="sub">{ui.dots(r["form_away"])} Elo {r["elo_away"]:.0f}</div></div></div>'
            f'{ui.prob_bar(r["p_home"], r["p_draw"], r["p_away"], big=True)}'
            f'<div class="plabels"><span>{ui.esc(r["home"])} <b>{ui.pct(r["p_home"])}</b></span><span>Draw <b>{ui.pct(r["p_draw"])}</b></span>'
            f'<span>{ui.esc(r["away"])} <b>{ui.pct(r["p_away"])}</b></span></div><div class="mkt">{market}'
            + (f' · <span style="color:#4ade80">★ Value: {ui.esc(vm[key])}</span>' if key in vm else "") + "</div></div>")
    st.markdown(hero, unsafe_allow_html=True)

    t_over, t_form, t_players, t_cards, t_h2h, t_odds = st.tabs(
        ["Overview", "Stats & form", "Players", "Cards & referee", "Head to head", "Odds & value"])

    # ---------------- overview
    with t_over:
        st.markdown(ui.tiles([
            ("Over 2.5 goals", ui.pct(r["p_over25"]), f"fair odds {ui.odds(r['p_over25'])}"),
            ("Both teams score", ui.pct(r["p_btts"]), f"fair odds {ui.odds(r['p_btts'])}"),
            (f"{r['home']} clean sheet", ui.pct(M[:, 0].sum()), f"fair odds {ui.odds(M[:, 0].sum())}"),
            (f"{r['away']} clean sheet", ui.pct(M[0, :].sum()), f"fair odds {ui.odds(M[0, :].sum())}"),
            ("Expected cards", f"{r['exp_cards']:.1f}", f"league avg {F['league_cards_avg'].iloc[0]:.1f}"),
        ]), unsafe_allow_html=True)
        a, b = st.columns([1.1, 1])
        with a:
            st.markdown("**Correct score chances**")
            g = [(i, j, M[i, j]) for i in range(6) for j in range(6)]
            hm = pd.DataFrame(g, columns=["home_goals", "away_goals", "p"])
            base = alt.Chart(hm).encode(x=alt.X("away_goals:O", title=f"{r['away']} goals", axis=alt.Axis(labelAngle=0)),
                                        y=alt.Y("home_goals:O", title=f"{r['home']} goals", sort="descending"))
            heat = base.mark_rect(cornerRadius=4).encode(color=alt.Color("p:Q", scale=alt.Scale(range=["#141b30", "#16a34a"]), legend=None),
                                                          tooltip=[alt.Tooltip("p:Q", format=".1%", title="chance")])
            txt = base.mark_text(fontSize=12).encode(text=alt.Text("p:Q", format=".0%"),
                                                     color=alt.value("#e6e9f2"))
            st.altair_chart((heat + txt).properties(height=300), width="stretch")
        with b:
            st.markdown("**Model vs bookmakers**")
            outs = ["Home", "Draw", "Away", "Over 2.5", "Under 2.5"]
            cols = ["home", "draw", "away", "over25", "under25"]
            comp = pd.DataFrame({"Outcome": outs * 3, "Source": ["Model (blended)"] * 5 + ["Model only"] * 5 + ["Bookmakers"] * 5,
                                 "p": [r[f"p_{c}"] for c in cols] + [r.get(f"p_{c}_raw", np.nan) for c in cols]
                                      + [r[f"mp_{c}"] for c in cols]}).dropna()
            ch = alt.Chart(comp).mark_bar(cornerRadiusEnd=4).encode(
                y=alt.Y("Outcome:N", sort=None, title=None), yOffset=alt.YOffset("Source:N", sort=["Model (blended)", "Model only", "Bookmakers"]),
                x=alt.X("p:Q", axis=alt.Axis(format="%"), title=None),
                color=alt.Color("Source:N", scale=alt.Scale(domain=["Model (blended)", "Model only", "Bookmakers"], range=["#22c55e", "#86efac", "#475569"]),
                                legend=alt.Legend(orient="top", title=None)),
                tooltip=["Outcome", "Source", alt.Tooltip("p:Q", format=".1%")]).properties(height=300)
            st.altair_chart(ch, width="stretch")
        ptab = match_players(r, F)
        if ptab is not None:
            both = pd.concat([ptab[0].assign(Team=r["home"]), ptab[1].assign(Team=r["away"])])
            if not both.empty:
                st.markdown("**Most likely scorers**")
                topp = both.sort_values("p_score", ascending=False).head(6)
                st.markdown(ui.tiles([(f"{p['player']} ({p['Team']})", ui.pct(p["p_score"]), f"anytime · fair odds {ui.odds(p['p_score'])}")
                                      for p in topp.to_dict("records")]), unsafe_allow_html=True)

    # ---------------- stats & form
    with t_form:
        def last(team, n=10):
            return list(fb.team.get(team, []))[-n:]

        def avg(recs, k):
            v = [x[k] for x in recs if not pd.isna(x[k])]
            return float(np.mean(v)) if v else np.nan

        hl, al = last(r["home"]), last(r["away"])
        hv = [x for x in fb.team.get(r["home"], []) if x["venue"] == "H"][-10:]
        av = [x for x in fb.team.get(r["away"], []) if x["venue"] == "A"][-10:]
        st.markdown(f'<div class="note">Averages over each team\'s last 10 games. '
                    f'<span style="color:{ui.HOME_C}">■ {ui.esc(r["home"])}</span> &nbsp; '
                    f'<span style="color:{ui.AWAY_C}">■ {ui.esc(r["away"])}</span>. The better side is highlighted.</div>',
                    unsafe_allow_html=True)
        st.markdown(ui.compare_rows([
            ("Points per game", avg(hl, "pts"), avg(al, "pts"), True),
            ("Points per game (home / away)", avg(hv, "pts"), avg(av, "pts"), True),
            ("Goals scored", avg(hl, "gf"), avg(al, "gf"), True),
            ("Goals conceded", avg(hl, "ga"), avg(al, "ga"), False),
            ("Shots", avg(hl, "sf"), avg(al, "sf"), True),
            ("Shots on target", avg(hl, "stf"), avg(al, "stf"), True),
            ("Shots on target against", avg(hl, "sta"), avg(al, "sta"), False),
            ("Corners", avg(hl, "cf"), avg(al, "cf"), True),
            ("Fouls committed", avg(hl, "fouls_for"), avg(al, "fouls_for"), False),
            ("Cards", avg(hl, "cards_for"), avg(al, "cards_for"), False),
        ]), unsafe_allow_html=True)
        st.markdown(ui.compare_rows([("Elo rating", r["elo_home"], r["elo_away"], True)], fmt="{:.0f}"), unsafe_allow_html=True)
        st.write("")
        a, b = st.columns(2)
        for col, team in ((a, r["home"]), (b, r["away"])):
            with col:
                st.markdown(f"**{team}: last 8**")
                st.markdown(ui.results_list(fb.recent(team, 8)), unsafe_allow_html=True)

    # ---------------- players
    with t_players:
        if ptab is None:
            stat = pl.read_status()
            msg = stat.get(r["div"])
            if r["div"] == "E0":
                st.warning("No Premier League player stats yet. They come from the free Fantasy Premier League feed.")
            else:
                st.info("Player stats for this league need a free API-Football key in `config.py` (see the README).")
            if msg:
                st.caption(f"Last attempt ({stat.get('updated', '?')}): {msg}")
            else:
                st.caption("The player download hasn't run yet.")
            if st.button("⬇️ Download player stats now", key=f"pl_{key}"):
                with st.spinner("Downloading player stats..."):
                    pl.update(matches)
                stat = pl.read_status()
                if str(stat.get(r["div"], "")).startswith("ok"):
                    st.cache_data.clear()
                    st.rerun()
                else:
                    st.error(f"Download failed: {stat.get(r['div'], 'unknown error')}")
        else:
            st.markdown('<div class="note">Chances are for this match: each player\'s share of their team\'s attack, applied to the '
                        'team\'s predicted goals, adjusted for expected minutes and availability. Card chances include the referee.</div>',
                        unsafe_allow_html=True)
            for team, (tab, missing) in ((r["home"], (ptab[0], ptab[2])), (r["away"], (ptab[1], ptab[3]))):
                st.markdown(f"#### {team}")
                if tab.empty:
                    st.caption("No player data for this team (check TEAM_ALIASES in config.py if the name differs).")
                    continue
                if missing > 0.10:
                    st.markdown(f'<span class="chip warn">⚠️ {100 * missing:.0f}% of the team\'s usual attacking output is injured, '
                                f'suspended or doubtful. The match model doesn\'t know this.</span>', unsafe_allow_html=True)
                out = tab[tab["avail"] > 0]
                st.dataframe(pd.DataFrame({
                    "Player": out["player"], "Pos": out["pos"], "Status": [pl.status_label(x) for x in out.to_dict("records")],
                    "Exp. mins": out["exp_min"].round(0), "Score": 100 * out["p_score"], "Score odds": pl.p_to_odds(out["p_score"]),
                    "Assist": 100 * out["p_assist"], "Score or assist": 100 * out["p_ga"], "Carded": 100 * out["p_card"],
                    "Card odds": pl.p_to_odds(out["p_card"]), "Goals": out["goals"], "xG": out["xg"], "Assists": out["assists"],
                    }).head(18).dropna(axis=1, how="all"), hide_index=True, width="stretch", column_config={
                    "Score": PCT_COL("Anytime scorer"), "Assist": PCT_COL("Assist"), "Score or assist": PCT_COL("Score or assist"),
                    "Carded": PCT_COL("Booked"), "Score odds": st.column_config.NumberColumn("Fair odds (score)", format="%.2f"),
                    "Card odds": st.column_config.NumberColumn("Fair odds (card)", format="%.2f"),
                    "xG": st.column_config.NumberColumn(format="%.1f"), "Exp. mins": st.column_config.NumberColumn(format="%.0f")})
                out_inj = tab[tab["avail"] < 1]
                if not out_inj.empty:
                    st.markdown("**Missing or doubtful:** " + " · ".join(
                        f"{x['player']} {pl.status_label(x)}" + (f" ({x['news']})" if x["news"] and x["news"] not in pl.status_label(x) else "") for x in out_inj.to_dict("records")))

    # ---------------- cards & referee
    with t_cards:
        names = sorted(fb.ref.keys())
        opts = ["(unknown referee)"] + names
        c1, c2 = st.columns([1, 3])
        with c1:
            pick = st.selectbox("Referee", opts, index=opts.index(ref) if ref in opts else 0,
                                help="Pick a different referee to see how the cards forecast changes")
        rsel = None if pick.startswith("(") else pick
        Fr = pd.DataFrame([fb.features_for(r["div"], r["season"], r["date"], r["home"], r["away"], rsel)])
        cp = model.predict(Fr).iloc[0]
        with c2:
            st.markdown(ui.tiles([("Expected cards", f"{cp['exp_cards']:.1f}", f"league avg {Fr['league_cards_avg'].iloc[0]:.1f}")] + [
                (f"Over {l} cards", ui.pct(cp[f'p_cards_over{l}']), f"fair {ui.odds(cp[f'p_cards_over{l}'])} · under {ui.odds(1 - cp[f'p_cards_over{l}'])}")
                for l in CARD_LINES]), unsafe_allow_html=True)
        n = 1 / model.card_alpha
        k = np.arange(0, 11)
        dist = pd.DataFrame({"cards": k, "p": nbinom.pmf(k, n, n / (n + cp["exp_cards"]))})
        a, b = st.columns([1.2, 1])
        with a:
            st.markdown("**How many cards?**")
            st.altair_chart(alt.Chart(dist).mark_bar(cornerRadiusEnd=4, color="#facc15").encode(
                x=alt.X("cards:O", title="Total cards", axis=alt.Axis(labelAngle=0)), y=alt.Y("p:Q", axis=alt.Axis(format="%"), title=None),
                tooltip=[alt.Tooltip("p:Q", format=".1%")]).properties(height=240), width="stretch")
            st.caption("The free data has no card odds. Compare these fair odds with your bookmaker: a higher price than the fair odds is potential value.")
        with b:
            if rsel:
                rows = list(fb.ref[rsel])
                card_idx = 100 * Fr["ref_card_ratio"].iloc[0]
                st.markdown(f"**{rsel}**")
                st.markdown(ui.tiles([
                    ("Games", f"{len(rows)}", "last 80 max"),
                    ("Cards / game", f"{np.nanmean([x['cards'] for x in rows]):.2f}", ""),
                    ("Card index", f"{card_idx:.0f}", "100 = league avg"),
                    ("Home win %", f"{100 * np.mean([x['home_win'] for x in rows]):.0f}%", ""),
                ]), unsafe_allow_html=True)
                st.dataframe(pd.DataFrame([{"Date": x["date"].strftime("%d %b %y"), "Match": f"{x['home']} v {x['away']}", "Score": x["score"],
                                            "Cards": x["cards"], "Fouls": x["fouls"]} for x in rows[-8:][::-1]]),
                             hide_index=True, width="stretch", height=250)
            else:
                st.info("Referee not appointed yet. The forecast uses an average referee.")
        if ptab is not None:
            both = pd.concat([ptab[0].assign(Team=r["home"]), ptab[1].assign(Team=r["away"])])
            if not both.empty:
                st.markdown("**Most likely to be booked** (with the appointed referee)")
                topc = both.sort_values("p_card", ascending=False).head(6)
                st.markdown(ui.tiles([(f"{p['player']} ({p['Team']})", ui.pct(p["p_card"]), f"fair odds {ui.odds(p['p_card'])}")
                                      for p in topc.to_dict("records")]), unsafe_allow_html=True)

    # ---------------- head to head
    with t_h2h:
        h, a_ = r["home"], r["away"]
        hh = matches[((matches["home"] == h) & (matches["away"] == a_)) | ((matches["home"] == a_) & (matches["away"] == h))]
        hh = hh.sort_values("date", ascending=False)
        if hh.empty:
            st.info(f"No meetings between {h} and {a_} in the last {config.HISTORY_SEASONS} seasons of data.")
        else:
            hw = ((hh["home"] == h) & (hh["fthg"] > hh["ftag"]) | (hh["away"] == h) & (hh["ftag"] > hh["fthg"])).sum()
            aw = ((hh["home"] == a_) & (hh["fthg"] > hh["ftag"]) | (hh["away"] == a_) & (hh["ftag"] > hh["fthg"])).sum()
            dr = (hh["fthg"] == hh["ftag"]).sum()
            tg = hh["fthg"] + hh["ftag"]
            st.markdown(ui.tiles([(f"{h} wins", str(hw), ""), ("Draws", str(dr), ""), (f"{a_} wins", str(aw), ""),
                                  ("Goals / game", f"{tg.mean():.2f}", f"over 2.5 in {100 * (tg > 2.5).mean():.0f}%"),
                                  ("BTTS", f"{100 * ((hh['fthg'] > 0) & (hh['ftag'] > 0)).mean():.0f}%", ""),
                                  ("Cards / game", f"{hh['cards'].mean():.1f}", "")]), unsafe_allow_html=True)
            st.dataframe(pd.DataFrame({"Date": hh["date"].dt.strftime("%d %b %Y"), "Home": hh["home"],
                                       "Score": hh["fthg"].astype(int).astype(str) + " – " + hh["ftag"].astype(int).astype(str),
                                       "Away": hh["away"], "Referee": hh["referee"], "Cards": hh["cards"]}),
                         hide_index=True, width="stretch")
            st.caption("Head-to-head records are a weak signal on their own. Squads change a lot, so the model leans on recent form instead.")

    # ---------------- odds & value
    with t_odds:
        rows = []
        for sel, (pc, oc, *_ ) in engine.MARKETS.items():
            p, o = r[pc], r.get(oc)
            edge = p * o - 1 if pd.notna(o) else np.nan
            ok = pd.notna(o) and edge >= S["min_edge"] and o <= S["max_odds"]
            rows.append({"Bet": sel, "Model": 100 * p, "Fair odds": 1 / p, "Bookmaker": o, "Edge %": 100 * edge if pd.notna(edge) else np.nan,
                         "Stake £": engine.kelly_stake(p, o, S["bankroll"], S["kelly"]) if ok else 0.0, "Value": "★" if ok else ""})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
            "Model": PCT_COL("Model chance"), "Fair odds": st.column_config.NumberColumn(format="%.2f"),
            "Bookmaker": st.column_config.NumberColumn(format="%.2f"), "Edge %": st.column_config.NumberColumn(format="%+.1f"),
            "Stake £": st.column_config.NumberColumn(format="%.2f")})
        st.caption(f"Edge = model chance × bookmaker odds − 1. ★ = edge of at least {100 * S['min_edge']:.0f}% at odds up to {S['max_odds']}. "
                   "Stakes use your Kelly settings (⚙️ above). Bookmaker odds are from the time of the last update.")
        st.markdown("#### Log a paper trade")
        sels = list(engine.MARKETS) + [f"Cards over {l}" for l in CARD_LINES] + [f"Cards under {l}" for l in CARD_LINES]
        c1, c2, c3, c4 = st.columns([2, 1, 1, 1], vertical_alignment="bottom")
        sel = c1.selectbox("Selection", sels)
        dflt = r.get(engine.MARKETS[sel][1]) if sel in engine.MARKETS else np.nan
        o = c2.number_input("Odds taken", 1.01, 100.0, float(dflt) if pd.notna(dflt) else 2.0, 0.01, key=f"odds_{key}_{sel}")
        stake = c3.number_input("Stake £", 0.0, 100000.0, 10.0, 1.0)
        if c4.button("Save", use_container_width=True):
            if sel in engine.MARKETS:
                mp = r[engine.MARKETS[sel][0]]
            else:
                line = float(sel.split()[-1])
                mp = r[f"p_cards_over{line}"] if "over" in sel else 1 - r[f"p_cards_over{line}"]
            pd.DataFrame([{"added": datetime.now().strftime("%Y-%m-%d %H:%M"), "date": r["date"].date(), "div": r["div"],
                           "home": r["home"], "away": r["away"], "selection": sel, "odds": o, "stake": stake,
                           "model_prob": round(float(mp), 4)}]).to_csv(
                config.PAPER_TRADES_CSV, mode="a", header=not config.PAPER_TRADES_CSV.exists(), index=False)
            st.toast("Paper trade saved. It settles automatically once the result is in.", icon="✅")


def match_players(r, F):
    """Returns (home table, away table, home missing share, away missing share), or None if no player data."""
    if players_df.empty or not (players_df["div"] == r["div"]).any():
        return None
    lg = F["league_cards_avg"].iloc[0]
    cf = r["exp_cards"] / lg if lg else 1.0
    th, mh = pl.team_player_predictions(players_df, r["home"], team_games(r["home"]), r["xg_home"], cf)
    ta, ma = pl.team_player_predictions(players_df, r["away"], team_games(r["away"]), r["xg_away"], cf)
    return th, ta, mh, ma


def page_value():
    header("Value bets", "Where the model's chance × the bookmaker's odds beats your minimum edge. Click a match to open it.")
    up = upcoming()
    c = engine.bet_candidates(up, S["min_edge"], S["max_odds"]) if not up.empty else pd.DataFrame()
    if c.empty:
        st.info("No value bets at your settings right now. That's normal: most weeks the bookmakers have it about right.")
        return
    c["stake"] = [engine.kelly_stake(p, o, S["bankroll"], S["kelly"]) for p, o in zip(c["model_prob"], c["odds"])]
    c = c.sort_values(["date", "time", "edge"], ascending=[True, True, False])
    st.markdown(ui.tiles([("Value bets", str(len(c)), f"min edge {100 * S['min_edge']:.0f}%"),
                          ("Total suggested stake", f"£{c['stake'].sum():.2f}", f"bankroll £{S['bankroll']:.0f}"),
                          ("Average edge", f"{100 * c['edge'].mean():.1f}%", "")]), unsafe_allow_html=True)
    st.dataframe(pd.DataFrame({
        "Kick-off": c["date"].dt.strftime("%a %d %b") + " " + c["time"].fillna(""),
        "Match": [ui.match_href(x) + "#" + x["home"] + " v " + x["away"] for x in c.to_dict("records")],
        "League": c["div"].map(config.LEAGUES), "Bet": c["selection"], "Odds": c["odds"],
        "Model": 100 * c["model_prob"], "Bookmakers": 100 * c["market_prob"], "Edge %": 100 * c["edge"], "Stake £": c["stake"]}),
        hide_index=True, width="stretch", column_config={
            "Match": st.column_config.LinkColumn("Match", display_text=r"#(.*)$"),
            "Model": st.column_config.NumberColumn("Model %", format="%.1f"), "Bookmakers": st.column_config.NumberColumn("Bookmakers %", format="%.1f"),
            "Edge %": st.column_config.NumberColumn(format="%+.1f"), "Stake £": st.column_config.NumberColumn(format="%.2f"),
            "Odds": st.column_config.NumberColumn(format="%.2f")})
    st.caption("A big gap between model and bookmakers usually means the model is missing news (injuries, rotation). Check before betting.")


def page_players():
    header("Players", "Season stats from Fantasy Premier League (Premier League) or API-Football (other leagues, needs a key).")
    if players_df.empty:
        st.info("No player stats yet. Click **Update data**. For leagues other than the Premier League, add a free API-Football key in `config.py`.")
        return
    p = players_df.copy()
    c1, c2, c3 = st.columns([2, 2, 3])
    divs = [d for d in config.LEAGUES if (p["div"] == d).any()]
    div = c1.selectbox("League", divs, format_func=lambda d: config.LEAGUES[d])
    p = p[p["div"] == div]
    team = c2.selectbox("Team", ["All teams"] + sorted(p["team"].dropna().unique()))
    if team != "All teams":
        p = p[p["team"] == team]
    pos = c3.pills("Position", ["GK", "DEF", "MID", "FWD"], selection_mode="multi", default=["GK", "DEF", "MID", "FWD"]) or ["GK", "DEF", "MID", "FWD"]
    p = p[p["pos"].isin(pos) & (p["minutes"] > 0)]
    p90 = lambda v: v / p["minutes"].clip(lower=1) * 90
    tab1, tab2 = st.tabs(["Season stats", "Injuries & doubts"])
    with tab1:
        st.dataframe(pd.DataFrame({
            "Player": p["player"], "Team": p["team"], "Pos": p["pos"], "Mins": p["minutes"], "Goals": p["goals"], "xG": p["xg"],
            "Assists": p["assists"], "xA": p["xa"], "Shots": p["shots"], "xG/90": p90(p["xg"]), "G+A/90": p90(p["goals"] + p["assists"]),
            "Yellow": p["yellow"], "Red": p["red"], "Cards/90": p90(p["yellow"] + p["red"]),
            "Status": [pl.status_label(x) for x in p.to_dict("records")]}).sort_values("Goals", ascending=False).dropna(axis=1, how="all"),
            hide_index=True, width="stretch", height=640, column_config={
                "xG": st.column_config.NumberColumn(format="%.1f"), "xA": st.column_config.NumberColumn(format="%.1f"),
                "xG/90": st.column_config.NumberColumn(format="%.2f"), "G+A/90": st.column_config.NumberColumn(format="%.2f"),
                "Cards/90": st.column_config.NumberColumn(format="%.2f")})
    with tab2:
        inj = p[(p["status"] != "a") | (p["chance"] < 100)]
        if inj.empty:
            st.info("No injuries or doubts reported.")
        else:
            st.dataframe(pd.DataFrame({"Player": inj["player"], "Team": inj["team"], "Pos": inj["pos"],
                                       "Status": [pl.status_label(x) for x in inj.to_dict("records")], "News": inj["news"],
                                       "Season mins": inj["minutes"]}).sort_values("Season mins", ascending=False),
                         hide_index=True, width="stretch")


def page_referees():
    header("Referees", "Card index: 100 = league average once adjusted for era and league. 120 = 20% more cards than average.")
    rt = fb.ref_table()
    if rt.empty:
        st.info("No referee data (referee names are only published for English leagues).")
        return
    c1, c2 = st.columns([1, 2])
    mg = c1.slider("Minimum games", 1, 80, 15)
    q = c2.text_input("Search referee", placeholder="e.g. Oliver")
    rt = rt[rt["games"] >= mg]
    if q:
        rt = rt[rt["referee"].str.contains(q, case=False)]
    rt = rt.sort_values("card_index", ascending=False)
    rt["league"] = rt["league"].map(config.LEAGUES).fillna(rt["league"])
    a, b = st.columns([3, 2])
    with a:
        st.dataframe(rt, hide_index=True, width="stretch", height=620, column_config={
            "referee": "Referee", "league": "League", "games": "Games",
            "cards_per_game": st.column_config.NumberColumn("Cards/game", format="%.2f"),
            "fouls_per_game": st.column_config.NumberColumn("Fouls/game", format="%.1f"),
            "reds_per_game": st.column_config.NumberColumn("Reds/game", format="%.2f"),
            "home_win_pct": st.column_config.NumberColumn("Home win %", format="%.0f"),
            "card_index": st.column_config.ProgressColumn("Card index", format="%.0f", min_value=50, max_value=150),
            "last_game": st.column_config.DateColumn("Last game", format="DD MMM YYYY")})
    with b:
        st.altair_chart(alt.Chart(rt).mark_bar(cornerRadiusEnd=4).encode(
            y=alt.Y("referee:N", sort="-x", title=None, axis=alt.Axis(labelOverlap=False)),
            x=alt.X("card_index:Q", title="Card index"),
            color=alt.condition("datum.card_index > 100", alt.value("#ef4444"), alt.value("#3b82f6")),
            tooltip=["referee", "games", alt.Tooltip("cards_per_game:Q", format=".2f")]).properties(height=max(300, 24 * len(rt))),
            width="stretch")


def page_teams():
    header("Teams", "Strength ratings and form over each team's last 10 games.")
    rows = []
    cutoff = matches["date"].max() - pd.Timedelta(days=120)
    for team, recs in fb.team.items():
        recs = list(recs)
        if not recs or recs[-1]["div"] not in config.LEAGUES or recs[-1]["date"] < cutoff:
            continue
        l10 = recs[-10:]
        rows.append({"Team": team, "League": config.LEAGUES.get(recs[-1]["div"]), "Elo": fb.elo.get(team),
                     "Form": "".join({"W": "🟩", "D": "⬜", "L": "🟥"}[x["result"]] for x in recs[-5:]),
                     "Pts last 5": sum(x["pts"] for x in recs[-5:]),
                     "Scored": np.mean([x["gf"] for x in l10]), "Conceded": np.mean([x["ga"] for x in l10]),
                     "SoT for": np.nanmean([x["stf"] for x in l10]), "SoT against": np.nanmean([x["sta"] for x in l10]),
                     "Cards": np.nanmean([x["cards_for"] for x in l10])})
    tt = pd.DataFrame(rows)
    lg = st.pills("League", list(config.LEAGUES), selection_mode="multi", default=list(config.LEAGUES),
                  format_func=lambda d: config.LEAGUES[d]) or list(config.LEAGUES)
    tt = tt[tt["League"].isin([config.LEAGUES[d] for d in lg])].sort_values("Elo", ascending=False)
    st.dataframe(tt, hide_index=True, width="stretch", height=720, column_config={
        "Elo": st.column_config.ProgressColumn("Elo", format="%.0f", min_value=float(tt["Elo"].min()) - 20, max_value=float(tt["Elo"].max())),
        **{c: st.column_config.NumberColumn(c + " /g", format="%.2f") for c in ["Scored", "Conceded", "SoT for", "SoT against", "Cards"]}})


def page_backtest():
    header("Backtest", "How the model would have done in past seasons, trained only on data from before each season.")
    sp = config.BACKTEST_DIR / "summary.json"
    if not sp.exists():
        st.info("Run `python main.py backtest` in the project folder to generate this.")
        return
    s = json.loads(sp.read_text())
    if "1x2_logloss_raw" not in s:
        st.warning("This backtest was made by an older version. Run `python main.py backtest` again to see the blending and tuning results.")
        return
    better = lambda a, b: "✅ beats bookmakers" if a < b - 1e-4 else ("➖ level with bookmakers" if a <= b + 1e-4 else "❌ bookmakers more accurate")
    bw = s.get("blend_weights") or {}
    st.markdown(ui.tiles([
        ("Matches tested", f"{s['matches']:,}", "seasons " + ", ".join(s["seasons"])),
        ("Result log loss: model only", f"{s['1x2_logloss_raw']:.4f}", better(s['1x2_logloss_raw'], s['1x2_logloss_market'])),
        ("Result log loss: blended", f"{s['1x2_logloss_blend']:.4f}", f"bookmakers {s['1x2_logloss_market']:.4f} · {better(s['1x2_logloss_blend'], s['1x2_logloss_market'])}"),
        ("O/U 2.5 log loss: blended", f"{s['ou25_logloss_blend']:.4f}", f"model only {s['ou25_logloss_raw']:.4f} · bookmakers {s['ou25_logloss_market']:.4f}"),
        ("Blend weight on model", f"{100 * (bw.get('1x2') or 0):.0f}% / {100 * (bw.get('ou25') or 0):.0f}%", "match result / over-under (rest = market)"),
    ]), unsafe_allow_html=True)
    st.markdown(ui.tiles([
        ("Value bets ROI (your settings)", f"{s['flat_roi_pct']:+.1f}%" if s["bets"] else "–", f"{s['bets']:,} bets, 1 unit each"),
        ("Closing line value", "–" if s["avg_clv_pct"] is None else f"{s['avg_clv_pct']:+.2f}%", "positive = beating the market"),
        ("Cards error", f"{s['cards_mae_model']:.2f}", f"vs {s['cards_mae_league_avg']:.2f} using league average"),
    ]), unsafe_allow_html=True)
    if (bw.get("1x2") or 0) <= 0.1:
        st.info("The backtest gives the model almost no weight for match results: the bookmakers' prices already contain what it knows. "
                "Any value bets left come from one bookmaker's price differing from the sharpest market price, not from the model.")
    st.caption("Log loss measures how good the probabilities are (lower is better). Positive closing line value is the best sign of a real edge.")
    bets = load_csv(config.BACKTEST_DIR / "bets.csv", _mtime(config.BACKTEST_DIR / "bets.csv"))
    if not bets.empty:
        daily = bets.groupby("date", as_index=False)["pnl_flat"].sum().sort_values("date")
        daily["profit"] = daily["pnl_flat"].cumsum()
        st.altair_chart(alt.Chart(daily).mark_area(line={"color": "#22c55e"}, color=alt.Gradient(
            gradient="linear", stops=[alt.GradientStop(color="rgba(34,197,94,0.35)", offset=0), alt.GradientStop(color="rgba(34,197,94,0)", offset=1)],
            x1=1, x2=1, y1=0, y2=1)).encode(x=alt.X("date:T", title=None), y=alt.Y("profit:Q", title="Cumulative profit (units)"))
            .properties(height=280, title="Profit from 1-unit stakes on every value bet"), width="stretch")
    tp = config.BACKTEST_DIR / "tuning.csv"
    if tp.exists():
        st.markdown("#### Which settings would have worked?")
        st.markdown('<div class="note">Every combination tested on the same past matches, sorted by closing line value. '
                    'ROI ranges are 95% intervals: if a range includes 0, the profit could easily be luck. '
                    'Choosing the best row after the fact flatters it, so treat small samples with suspicion.</div>', unsafe_allow_html=True)
        t = pd.read_csv(tp).sort_values("clv_pct", ascending=False)
        t["ROI range"] = t.apply(lambda x: f"{x.roi_low:+.0f}% to {x.roi_high:+.0f}%" if pd.notna(x.roi_low) else "–", axis=1)
        st.dataframe(t[["probabilities", "min_edge_pct", "max_odds", "bets", "roi_pct", "ROI range", "clv_pct", "hit_pct"]],
                     hide_index=True, width="stretch", height=330, column_config={
                         "probabilities": "Probabilities", "min_edge_pct": st.column_config.NumberColumn("Min edge %", format="%d"),
                         "max_odds": st.column_config.NumberColumn("Max odds", format="%.1f"), "bets": "Bets",
                         "roi_pct": st.column_config.NumberColumn("ROI %", format="%+.1f"),
                         "clv_pct": st.column_config.NumberColumn("CLV %", format="%+.2f"),
                         "hit_pct": st.column_config.NumberColumn("Hit %", format="%.0f")})
        bs = s.get("best_setting")
        if bs and bs.get("clv_pct", 0) > 0 and st.button(f"Use min edge {bs['min_edge_pct']}% and max odds {bs['max_odds']:.0f} in my settings"):
            S.update(min_edge=bs["min_edge_pct"] / 100, max_odds=float(bs["max_odds"]))
            SETTINGS_FILE.write_text(json.dumps(S))
            for k in ("set_min_edge", "set_max_odds"):
                st.session_state.pop(k, None)
            st.toast("Settings updated", icon="✅")
            st.rerun()
    a, b = st.columns(2)
    with a:
        bm = pd.read_csv(config.BACKTEST_DIR / "by_market.csv")
        st.markdown("**By market**")
        st.dataframe(bm, hide_index=True, width="stretch", column_config={
            "selection": "Market", "bets": "Bets", "roi_pct": st.column_config.NumberColumn("ROI %", format="%+.1f"),
            "avg_odds": st.column_config.NumberColumn("Avg odds", format="%.2f"), "avg_clv": st.column_config.NumberColumn("Avg CLV %", format="%+.2f")})
        st.markdown("**Cards model**")
        st.dataframe(pd.DataFrame([{"Line": f"Over {l}", "Predicted": f"{100 * s[f'cards_over{l}_pred_rate']:.1f}%",
                                    "Actual": f"{100 * s[f'cards_over{l}_actual_rate']:.1f}%"} for l in CARD_LINES]), hide_index=True, width="stretch")
    with b:
        cal = pd.read_csv(config.BACKTEST_DIR / "calibration.csv")
        cal = cal[cal["n"] >= 30]
        line = alt.Chart(pd.DataFrame({"x": [0, 1], "y": [0, 1]})).mark_line(strokeDash=[4, 4], color="#64748b").encode(x="x", y="y")
        pts = alt.Chart(cal).mark_circle(size=110, color="#22c55e").encode(
            x=alt.X("predicted:Q", title="Model said", axis=alt.Axis(format="%")), y=alt.Y("actual:Q", title="Actually happened", axis=alt.Axis(format="%")),
            tooltip=[alt.Tooltip("predicted:Q", format=".1%"), alt.Tooltip("actual:Q", format=".1%"), "n"])
        st.altair_chart((line + pts).properties(height=330, title="Calibration: dots on the line = honest probabilities"), width="stretch")


def page_paper():
    header("Paper trades", "Practice bets logged from the match centre. They settle automatically when results come in.")
    if not config.PAPER_TRADES_CSV.exists():
        st.info("No paper trades yet. Open a match and use **Odds & value → Log a paper trade**.")
        return
    pt = pd.read_csv(config.PAPER_TRADES_CSV, parse_dates=["date"])
    res = {(d, h, a): (hg, ag, c) for d, h, a, hg, ag, c in matches[["date", "home", "away", "fthg", "ftag", "cards"]].itertuples(index=False)}

    def outcome(t):
        if (t.date, t.home, t.away) not in res:
            return None
        hg, ag, cards = res[(t.date, t.home, t.away)]
        if t.selection.startswith("Cards"):
            line = float(t.selection.split()[-1])
            return float(cards > line) if "over" in t.selection else float(cards < line)
        return engine.settle(t.selection, hg, ag)

    pt["won"] = [outcome(t) for t in pt.itertuples()]
    pt["status"] = pt["won"].map({1.0: "✅ Won", 0.0: "❌ Lost"}).fillna("⏳ Pending")
    pt["pnl"] = np.where(pt["won"] == 1, pt["stake"] * (pt["odds"] - 1), np.where(pt["won"] == 0, -pt["stake"], 0.0))
    st_ = pt[pt["won"].notna()]
    profit = st_["pnl"].sum()
    st.markdown(ui.tiles([("Settled", str(len(st_)), f"{(pt['won'].isna()).sum()} pending"),
                          ("Profit", f"{'-' if profit < 0 else '+'}£{abs(profit):.2f}", ""),
                          ("ROI", f"{100 * profit / st_['stake'].sum():+.1f}%" if st_["stake"].sum() else "–", ""),
                          ("Hit rate", f"{100 * st_['won'].mean():.0f}%" if len(st_) else "–", "")]), unsafe_allow_html=True)
    show = pt.sort_values("date", ascending=False)
    st.dataframe(pd.DataFrame({"Date": show["date"].dt.strftime("%d %b %Y"), "Match": show["home"] + " v " + show["away"],
                               "Bet": show["selection"], "Odds": show["odds"], "Stake £": show["stake"], "Model %": 100 * show["model_prob"],
                               "Result": show["status"], "P&L £": show["pnl"]}), hide_index=True, width="stretch", column_config={
        "Model %": st.column_config.NumberColumn(format="%.1f"), "P&L £": st.column_config.NumberColumn(format="%+.2f"),
        "Stake £": st.column_config.NumberColumn(format="%.2f"), "Odds": st.column_config.NumberColumn(format="%.2f")})


pg = st.navigation([
    st.Page(page_matches, title="Matches", icon="⚽", default=True),
    st.Page(page_value, title="Value bets", icon="💰", url_path="value-bets"),
    st.Page(page_players, title="Players", icon="🏃", url_path="players"),
    st.Page(page_referees, title="Referees", icon="🟨", url_path="referees"),
    st.Page(page_teams, title="Teams", icon="📈", url_path="teams"),
    st.Page(page_backtest, title="Backtest", icon="🧪", url_path="backtest"),
    st.Page(page_paper, title="Paper trades", icon="📒", url_path="paper-trades"),
], position="top")
pg.run()
