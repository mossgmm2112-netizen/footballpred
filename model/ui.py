"""Styling and small HTML building blocks for the dashboard."""
from __future__ import annotations

import html
from urllib.parse import quote

import pandas as pd

HOME_C, DRAW_C, AWAY_C = "#3b82f6", "#64748b", "#f59e0b"

CSS = """
<style>
.block-container {padding-top: 3.6rem; padding-bottom: 3rem; max-width: 1380px;}
h1, h2, h3 {letter-spacing: -0.01em;}
a.mlink, a.mlink:hover {text-decoration: none !important; color: inherit !important;}
.card {display: block; background: #141b30; border: 1px solid #222b47; border-radius: 16px; padding: 16px 18px 14px; margin-bottom: 14px;
       transition: border-color .15s, transform .15s, box-shadow .15s;}
a.mlink.card:hover {border-color: #22c55e; transform: translateY(-2px); box-shadow: 0 8px 24px rgba(0,0,0,.35);}
.mc-top {display: flex; justify-content: space-between; font-size: 11.5px; color: #8b93a7; text-transform: uppercase; letter-spacing: .06em;}
.mc-team {display: flex; justify-content: space-between; align-items: center; font-size: 17px; font-weight: 600; padding: 2px 0; color: #eef1f8;}
.mc-teams {display: block; margin: 10px 0 12px;}
.dots {display: inline-flex; gap: 3px;}
.dots span {display: inline-block; width: 8px; height: 8px; border-radius: 50%;}
.dots .W {background: #22c55e;} .dots .D {background: #64748b;} .dots .L {background: #ef4444;}
.pbar span {display: block; height: 100%;}
.pbar {display: flex; height: 8px; border-radius: 6px; overflow: hidden; gap: 2px;}
.pbar.big {height: 14px; border-radius: 8px;}
.plabels {display: flex; justify-content: space-between; font-size: 12.5px; color: #aab2c5; margin-top: 6px;}
.plabels b {color: #eef1f8;}
.chips {display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px;}
.chip {background: #1c2542; border-radius: 999px; padding: 3px 10px; font-size: 12px; color: #c7cee0; white-space: nowrap;}
.chip.value {background: rgba(34,197,94,.14); color: #4ade80; border: 1px solid rgba(34,197,94,.35);}
.chip.warn {background: rgba(245,158,11,.12); color: #fbbf24; border: 1px solid rgba(245,158,11,.3);}
.day {font-size: 13px; font-weight: 700; color: #8b93a7; text-transform: uppercase; letter-spacing: .08em; margin: 18px 0 8px;}
.hero {background: linear-gradient(135deg, #16203d 0%, #121831 60%, #0f1529 100%); border: 1px solid #243056;
       border-radius: 20px; padding: 22px 26px 20px; margin-bottom: 8px;}
.hero-meta {font-size: 12px; color: #8b93a7; text-transform: uppercase; letter-spacing: .08em; text-align: center;}
.hero-grid {display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 16px; margin: 14px 0 18px;}
.hero-team .name {font-size: 30px; font-weight: 800; color: #f3f5fb; line-height: 1.1;}
.hero-team .sub {font-size: 13px; color: #9aa3b8; margin-top: 6px; display: flex; gap: 10px; align-items: center;}
.hero-team.right {text-align: right;} .hero-team.right .sub {justify-content: flex-end;}
.hero-mid {text-align: center; min-width: 170px;}
.hero-mid .xg {font-size: 28px; font-weight: 800; color: #f3f5fb;}
.hero-mid .lbl {font-size: 11px; color: #8b93a7; text-transform: uppercase; letter-spacing: .08em;}
.hero-mid .ms {font-size: 13px; color: #c7cee0; margin-top: 6px;}
.mkt {font-size: 12px; color: #7f88a0; margin-top: 6px; text-align: center;}
.tiles {display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; margin: 6px 0 14px;}
.tile {background: #141b30; border: 1px solid #222b47; border-radius: 14px; padding: 12px 14px;}
.tile .k {font-size: 11.5px; color: #8b93a7; text-transform: uppercase; letter-spacing: .05em;}
.tile .v {font-size: 24px; font-weight: 750; color: #f3f5fb; margin-top: 2px;}
.tile .s {font-size: 12px; color: #8b93a7;}
.cmp {display: grid; grid-template-columns: 56px 1fr 170px 1fr 56px; align-items: center; gap: 10px; padding: 7px 0; border-bottom: 1px solid #1c2440;}
.cmp .val {font-weight: 700; color: #eef1f8; font-size: 14px;}
.cmp .val.r {text-align: right;}
.cmp .lab {text-align: center; color: #9aa3b8; font-size: 12.5px;}
.cmp .bar {height: 8px; background: #1c2542; border-radius: 5px; overflow: hidden; display: flex;}
.cmp .bar.l {justify-content: flex-end;}
.res {display: grid; grid-template-columns: 54px 22px 1fr 46px 26px; gap: 8px; align-items: center; padding: 6px 0; border-bottom: 1px solid #1c2440; font-size: 13.5px;}
.res .d {color: #8b93a7; font-size: 12px;} .res .ha {color: #8b93a7; font-size: 12px;} .res .sc {font-weight: 700; text-align: center;}
.pill {display: inline-block; width: 22px; height: 22px; line-height: 22px; text-align: center; border-radius: 6px; font-size: 12px; font-weight: 800; color: #0b1020;}
.pill.W {background: #22c55e;} .pill.D {background: #94a3b8;} .pill.L {background: #ef4444; color: #fff;}
.note {font-size: 12.5px; color: #8b93a7;}
.brand {font-size: 22px; font-weight: 800; letter-spacing: -0.02em;}
.brand span {color: #22c55e;}
div[data-testid="stPopover"] button, .stButton button {border-radius: 10px;}
</style>
"""


def esc(s) -> str:
    return html.escape("" if s is None or (isinstance(s, float) and pd.isna(s)) else str(s))


def match_key(r) -> str:
    return f"{r['div']}_{pd.Timestamp(r['date']):%Y%m%d}_{r['home']}_{r['away']}"


def match_href(r) -> str:
    return "./?match=" + quote(match_key(r))


def dots(form: str) -> str:
    form = form if isinstance(form, str) else ""
    return '<span class="dots">' + "".join(f'<span class="{c}" title="{c}"></span>' for c in form[-5:]) + "</span>"


def prob_bar(ph, pd_, pa, big=False) -> str:
    def seg(p, c):
        return f'<span style="width:{max(p, 0.005) * 100:.1f}%;background:{c}"></span>'
    return f'<span class="pbar{" big" if big else ""}">{seg(ph, HOME_C)}{seg(pd_, DRAW_C)}{seg(pa, AWAY_C)}</span>'


def pct(x, d=0) -> str:
    return "–" if x is None or pd.isna(x) else f"{100 * x:.{d}f}%"


def odds(p) -> str:
    return "–" if p is None or pd.isna(p) or p <= 0 else f"{1 / p:.2f}"


def match_card(r, value_text: str | None, started: bool = False) -> str:
    ko = r["time"] if isinstance(r["time"], str) else "TBC"
    ref = r["referee"] if isinstance(r["referee"], str) else "Ref TBC"
    chips = [f'<span class="chip">xG {r["xg_home"]:.1f} – {r["xg_away"]:.1f}</span>',
             f'<span class="chip">O2.5 {pct(r["p_over25"])}</span>',
             f'<span class="chip">🟨 {r["exp_cards"]:.1f}</span>',
             f'<span class="chip">{esc(ref)}</span>']
    if value_text:
        chips.insert(0, f'<span class="chip value">★ {esc(value_text)}</span>')
    if started:
        chips.insert(0, '<span class="chip warn">Kicked off</span>')
    return (f'<a class="mlink card" href="{match_href(r)}" target="_self">'
            f'<span class="mc-top"><span>{esc(r["league_name"])}</span><span>{esc(ko)}</span></span>'
            f'<span class="mc-teams"><span class="mc-team"><span>{esc(r["home"])}</span>{dots(r.get("form_home"))}</span>'
            f'<span class="mc-team"><span>{esc(r["away"])}</span>{dots(r.get("form_away"))}</span></span>'
            f'{prob_bar(r["p_home"], r["p_draw"], r["p_away"])}'
            f'<span class="plabels"><span>Home <b>{pct(r["p_home"])}</b></span><span>Draw <b>{pct(r["p_draw"])}</b></span>'
            f'<span>Away <b>{pct(r["p_away"])}</b></span></span>'
            f'<span class="chips">{"".join(chips)}</span></a>')


def tiles(items: list[tuple[str, str, str]]) -> str:
    return '<div class="tiles">' + "".join(
        f'<div class="tile"><div class="k">{esc(k)}</div><div class="v">{v}</div><div class="s">{esc(s)}</div></div>'
        for k, v, s in items) + "</div>"


def compare_rows(rows: list[tuple[str, float, float, bool]], fmt="{:.2f}") -> str:
    """rows: (label, home value, away value, higher_is_better)."""
    out = []
    for lab, h, a, better_high in rows:
        if pd.isna(h) or pd.isna(a):
            continue
        mx = max(abs(h), abs(a), 1e-9)
        hb, ab = (h > a, a > h) if better_high else (h < a, a < h)
        hc = HOME_C if hb or h == a else "#334064"
        ac = AWAY_C if ab or h == a else "#334064"
        out.append(f'<div class="cmp"><div class="val">{fmt.format(h)}</div>'
                   f'<div class="bar l"><div style="width:{100 * abs(h) / mx:.0f}%;background:{hc}"></div></div>'
                   f'<div class="lab">{esc(lab)}</div>'
                   f'<div class="bar"><div style="width:{100 * abs(a) / mx:.0f}%;background:{ac}"></div></div>'
                   f'<div class="val r">{fmt.format(a)}</div></div>')
    return "".join(out)


def results_list(recs: list[dict]) -> str:
    out = []
    for x in recs:
        out.append(f'<div class="res"><span class="d">{x["date"]:%d %b}</span><span class="ha">{"H" if x["venue"] == "H" else "A"}</span>'
                   f'<span>{esc(x["opp"])}</span><span class="sc">{int(x["gf"])}-{int(x["ga"])}</span>'
                   f'<span class="pill {x["result"]}">{x["result"]}</span></div>')
    return "".join(out)
