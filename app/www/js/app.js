import * as api from "./api.js";
import { inplay } from "./inplay.js";

const $view = document.getElementById("view");
const S = { data: null, fromCache: false, loadErr: null, live: [], liveAt: 0, liveErr: null, update: null, timers: [], tab: {}, details: {} };
const LIVE = new Set(["1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT", "SUSP"]);

// ------------------------------------------------------------------ helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x, d = 0) => (x == null || isNaN(x) ? "–" : `${(100 * x).toFixed(d)}%`);
const fair = (p) => (p == null || p <= 0 ? "–" : (1 / p).toFixed(2));
const n2 = (x, d = 2) => (x == null || isNaN(x) ? "–" : (+x).toFixed(d));
const kickTime = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const dayKey = (iso) => { const d = new Date(iso); return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`; };
function dayLabel(iso) {
  const d = new Date(iso), t = new Date(); t.setHours(0, 0, 0, 0);
  const diff = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - t) / 864e5);
  return diff === 0 ? "Today" : diff === 1 ? "Tomorrow" : d.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
}
function ago(iso) {
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
}
function toast(msg) { const t = document.getElementById("toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 2600); }
const dots = (form) => `<span class="dots">${(form || "").slice(-5).split("").map((c) => `<i class="${c}"></i>`).join("")}</span>`;
const bar3 = (h, d, a, big) => `<div class="pbar${big ? " big" : ""}"><i style="width:${(100 * h).toFixed(1)}%;background:var(--home)"></i><i style="width:${(100 * d).toFixed(1)}%;background:var(--draw)"></i><i style="width:${(100 * a).toFixed(1)}%;background:var(--away)"></i></div>`;
const tiles = (arr) => `<div class="tiles">${arr.map(([k, v, s]) => `<div class="tile"><div class="k">${esc(k)}</div><div class="v">${v}</div>${s ? `<div class="s">${s}</div>` : ""}</div>`).join("")}</div>`;
function clearTimers() { S.timers.forEach(clearInterval); S.timers = []; }
const isLive = (L) => L && LIVE.has(L.status);

function preOf(m) { return m ? { xg_home: m.xg_home, xg_away: m.xg_away } : { xg_home: 1.45, xg_away: 1.15 }; }
function liveProbs(m, L) {
  const snaps = api.getSnaps(L.id);
  return inplay(preOf(m), L, api.recentDelta(snaps, L));
}
function liveFor(m) { return S.live.find((L) => { const p = api.findPrediction(S.data, L); return p && p.id === m.id; }); }

// ------------------------------------------------------------------ data loading
async function loadData(force) {
  try {
    const r = await api.loadPredictions(force);
    S.data = r.data; S.fromCache = r.fromCache; S.loadErr = r.error || null;
  } catch (e) { S.loadErr = String(e.message || e); }
  const first = S.data?.matches?.[0];
  if (first) api.setDemoMatch(first);
  renderTop();
}
async function refreshLive() {
  const s = api.getSettings();
  if (!s.apiKey && !s.demo) { S.live = []; S.liveErr = null; return; }
  try { S.live = await api.liveFixtures(); S.liveErr = null; } catch (e) { S.liveErr = e.message; }
  S.liveAt = Date.now();
}
function renderTop() {
  const el = document.getElementById("topinfo");
  if (!S.data) { el.textContent = ""; return; }
  const q = api.quota.remaining != null ? ` · API ${api.quota.remaining} left` : "";
  el.innerHTML = `Updated ${ago(S.data.generated_at)}${q}`;
}

// ------------------------------------------------------------------ cards
function matchCard(m, L) {
  const value = (m.value || []).sort((a, b) => b.edge - a.edge)[0];
  let probs = m.p, scoreH = "", scoreA = "", right = kickTime(m.kickoff), chips = [];
  if (isLive(L)) {
    const lp = liveProbs(m, L);
    probs = { home: lp.p_home, draw: lp.p_draw, away: lp.p_away };
    scoreH = `<span class="sc">${L.goals_home}</span>`; scoreA = `<span class="sc">${L.goals_away}</span>`;
    right = `<span><span class="livedot"></span>${L.status === "HT" ? "HT" : L.minute + "'"}</span>`;
    chips.push(`<span class="chip live">LIVE</span>`, `<span class="chip">Pre-match ${pct(m.p.home)} · ${pct(m.p.draw)} · ${pct(m.p.away)}</span>`);
  } else {
    if (value) chips.push(`<span class="chip value">★ ${esc(value.selection)} @ ${n2(value.odds)}</span>`);
    chips.push(`<span class="chip">xG ${n2(m.xg_home, 1)} – ${n2(m.xg_away, 1)}</span>`, `<span class="chip">O2.5 ${pct(m.p.over25)}</span>`,
      `<span class="chip">🟨 ${n2(m.cards?.expected, 1)}</span>`, `<span class="chip">${esc(m.referee || "Ref TBC")}</span>`);
  }
  return `<a class="card" href="#/m/${encodeURIComponent(m.id)}">
    <div class="mc-top"><span>${esc(m.league)}</span>${right}</div>
    <div class="mc-teams"><div class="mc-team"><span>${esc(m.home)}</span>${scoreH || dots(m.home_team?.form)}</div>
    <div class="mc-team"><span>${esc(m.away)}</span>${scoreA || dots(m.away_team?.form)}</div></div>
    ${bar3(probs.home, probs.draw, probs.away)}
    <div class="plabels"><span>Home <b>${pct(probs.home)}</b></span><span>Draw <b>${pct(probs.draw)}</b></span><span>Away <b>${pct(probs.away)}</b></span></div>
    <div class="chips">${chips.join("")}</div></a>`;
}
function liveOnlyCard(L) {
  const lp = liveProbs(null, L);
  return `<a class="card" href="#/l/${L.id}"><div class="mc-top"><span>${esc(L.league)}</span><span><span class="livedot"></span>${L.status === "HT" ? "HT" : L.minute + "'"}</span></div>
    <div class="mc-teams"><div class="mc-team"><span>${esc(L.homeName)}</span><span class="sc">${L.goals_home}</span></div>
    <div class="mc-team"><span>${esc(L.awayName)}</span><span class="sc">${L.goals_away}</span></div></div>
    ${bar3(lp.p_home, lp.p_draw, lp.p_away)}
    <div class="plabels"><span>Home <b>${pct(lp.p_home)}</b></span><span>Draw <b>${pct(lp.p_draw)}</b></span><span>Away <b>${pct(lp.p_away)}</b></span></div>
    <div class="chips"><span class="chip live">LIVE</span><span class="chip">No pre-match prediction: using league averages</span></div></a>`;
}

// ------------------------------------------------------------------ views
function banners() {
  const out = [];
  if (S.update?.available) out.push(`<div class="banner"><span>Update available: ${esc(S.update.rel.tag)}</span><button class="btn small" data-act="install">Install</button></div>`);
  if (S.loadErr && S.data) out.push(`<div class="banner warn">Couldn't refresh predictions (${esc(S.loadErr)}). Showing the last saved copy.</div>`);
  if (S.data && Date.now() - new Date(S.data.generated_at) > 36 * 36e5) out.push(`<div class="banner warn">Predictions are ${ago(S.data.generated_at)} old. Check the data workflow in Settings.</div>`);
  return out.join("");
}

function viewMatches() {
  if (!S.data) return S.loadErr ? `<div class="banner err">Couldn't load predictions: ${esc(S.loadErr)}</div><p class="note">The first prediction run on GitHub may not have finished yet. Check Settings → Predictions.</p>` : `<div class="loading">Loading…</div>`;
  const now = Date.now();
  const upcoming = S.data.matches.filter((m) => new Date(m.kickoff) > now - 2.5 * 36e5).sort((a, b) => new Date(a.kickoff) - new Date(b.kickoff));
  const liveMatched = new Set();
  let html = banners();
  const liveNow = S.live.filter(isLive);
  if (liveNow.length) {
    html += `<div class="day">🔴 Live now</div>`;
    for (const L of liveNow) {
      const m = api.findPrediction(S.data, L);
      if (m) { liveMatched.add(m.id); html += matchCard(m, L); } else html += liveOnlyCard(L);
    }
  }
  let last = "";
  for (const m of upcoming) {
    if (liveMatched.has(m.id)) continue;
    const k = dayKey(m.kickoff);
    if (k !== last) { html += `<div class="day">${dayLabel(m.kickoff)}</div>`; last = k; }
    html += matchCard(m, null);
  }
  if (!upcoming.length && !liveNow.length) html += `<div class="empty">No upcoming fixtures yet. They usually appear a few days before each round.</div>`;
  return html;
}

function viewLive() {
  const s = api.getSettings();
  let html = `<h2>Live</h2>`;
  if (!s.apiKey && !s.demo) return html + `<div class="banner warn">Live stats need a free API-Football key. Add it in Settings, or switch on the demo match to try the live screen.</div><a class="btn sec" style="display:block;text-align:center" href="#/settings">Open Settings</a>`;
  html += `<div style="display:flex;justify-content:space-between;align-items:center"><span class="note">${S.liveAt ? "Updated " + new Date(S.liveAt).toLocaleTimeString() : ""}${api.quota.remaining != null ? ` · ${api.quota.remaining} API calls left today` : ""}</span><button class="btn small sec" data-act="reload-live">↻ Refresh</button></div>`;
  if (S.liveErr) html += `<div class="banner err">${esc(S.liveErr)}</div>`;
  const live = S.live.filter(isLive);
  if (!live.length) html += `<div class="empty">No live games in your leagues right now.</div>`;
  for (const L of live) { const m = api.findPrediction(S.data, L); html += m ? matchCard(m, L) : liveOnlyCard(L); }
  html += `<p class="note">Auto-refreshes every ${s.refreshSec}s while this screen is open (1 API call each time).</p>`;
  return html;
}

function edgesFor(m) {
  const mk = [["Home", "home"], ["Draw", "draw"], ["Away", "away"], ["Over 2.5", "over25"], ["Under 2.5", "under25"]];
  return mk.map(([label, k]) => ({ label, p: m.p[k], odds: m.odds?.[k], mkt: m.market?.[k] ?? (k === "under25" && m.market?.over25 != null ? 1 - m.market.over25 : null) }))
    .map((x) => ({ ...x, edge: x.p != null && x.odds ? x.p * x.odds - 1 : null }));
}
function viewValue() {
  if (!S.data) return viewMatches();
  const s = api.getSettings();
  const rows = [];
  for (const m of S.data.matches) {
    if (new Date(m.kickoff) < Date.now()) continue;
    for (const e of edgesFor(m)) if (e.edge != null && e.edge >= s.minEdge && e.odds <= s.maxOdds) rows.push({ m, ...e });
  }
  rows.sort((a, b) => new Date(a.m.kickoff) - new Date(b.m.kickoff) || b.edge - a.edge);
  const bt = S.data.backtest || {};
  let html = `<h2>Value bets</h2>
    <div class="section"><div class="field"><label>Minimum edge: <b id="me">${Math.round(s.minEdge * 100)}%</b></label><input type="range" min="0" max="20" step="1" value="${Math.round(s.minEdge * 100)}" data-set="minEdge" data-scale="0.01"></div>
    <div class="field"><label>Maximum odds: <b>${s.maxOdds}</b></label><input type="range" min="2" max="12" step="0.5" value="${s.maxOdds}" data-set="maxOdds"></div>
    ${bt.avg_clv_pct != null ? `<p class="note">Backtest: ${bt.bets} bets, ROI ${n2(bt.flat_roi_pct, 1)}%, closing line value ${n2(bt.avg_clv_pct, 2)}%. ${bt.avg_clv_pct > 0 ? "Positive CLV is a good sign." : "Negative CLV: the model hasn't beaten the market. Be careful."}</p>` : ""}</div>`;
  if (!rows.length) return html + `<div class="empty">No value bets at these settings.</div>`;
  html += `<div class="list">` + rows.map((r) => `<a class="li" href="#/m/${encodeURIComponent(r.m.id)}"><div class="grow"><div><b>${esc(r.label)}</b> @ ${n2(r.odds)}</div>
    <div class="muted">${esc(r.m.home)} v ${esc(r.m.away)} · ${dayLabel(r.m.kickoff)} ${kickTime(r.m.kickoff)}</div></div>
    <div class="r"><div class="up"><b>+${(100 * r.edge).toFixed(1)}%</b></div><div class="muted">model ${pct(r.p)} · mkt ${pct(r.mkt)}</div></div></a>`).join("") + `</div>`;
  return html + `<p class="note">Edge = model chance × bookmaker odds − 1. Odds are from the last prediction run, so check the current price first.</p>`;
}

// ---------------- match centre
function hero(m, L, lp) {
  const live = isLive(L) || (L && L.status === "FT");
  const home = m ? m.home : L.homeName, away = m ? m.away : L.awayName;
  const p = lp ? { home: lp.p_home, draw: lp.p_draw, away: lp.p_away } : m.p;
  const meta = m ? `${m.league} · ${dayLabel(m.kickoff)} ${kickTime(m.kickoff)} · ${m.referee ? "Ref " + m.referee : "Ref TBC"}` : L.league;
  const mid = live
    ? `<div class="score">${L.goals_home} – ${L.goals_away}</div><div class="min">${L.status === "FT" ? "Full time" : L.status === "HT" ? "Half time" : `<span class="livedot"></span>${L.minute}'`}</div>`
    : `<div class="big">${n2(m.xg_home)} – ${n2(m.xg_away)}</div><div class="lbl">expected goals</div>`;
  const sub = (side) => m ? `${side === "home" ? `Elo ${Math.round(m.home_team?.elo || 0)} ${dots(m.home_team?.form)}` : `${dots(m.away_team?.form)} Elo ${Math.round(m.away_team?.elo || 0)}`}` : "";
  const foot = live && m ? `Pre-match: ${pct(m.p.home)} · ${pct(m.p.draw)} · ${pct(m.p.away)}` :
    m?.market?.home != null ? `Bookmakers: ${pct(m.market.home)} · ${pct(m.market.draw)} · ${pct(m.market.away)}` : "";
  return `<div class="hero"><div class="meta">${esc(meta)}</div><div class="row">
    <div class="tm">${esc(home)}<div class="sub">${sub("home")}</div></div><div class="mid">${mid}</div>
    <div class="tm r">${esc(away)}<div class="sub">${sub("away")}</div></div></div>
    ${bar3(p.home, p.draw, p.away, true)}
    <div class="plabels"><span>${live ? "Live " : ""}Home <b>${pct(p.home)}</b></span><span>Draw <b>${pct(p.draw)}</b></span><span>Away <b>${pct(p.away)}</b></span></div>
    <div class="mkt">${esc(foot)}</div></div>`;
}

function probChart(m, snaps) {
  const pts = [];
  if (m) pts.push({ minute: 0, p_home: m.p.home, p_draw: m.p.draw, p_away: m.p.away });
  for (const s of snaps) pts.push(s);
  if (pts.length < 2) return `<p class="note">The chart fills in as the match goes on (one point per refresh).</p>`;
  const W = 340, H = 150, x = (t) => 24 + (t / 95) * (W - 30), y = (p) => 8 + (1 - p) * (H - 26);
  const line = (k, c) => `<polyline fill="none" stroke="${c}" stroke-width="2.2" points="${pts.map((q) => `${x(q.minute).toFixed(1)},${y(q[k]).toFixed(1)}`).join(" ")}"/>`;
  const grid = [0, 0.25, 0.5, 0.75, 1].map((g) => `<line x1="24" x2="${W - 6}" y1="${y(g)}" y2="${y(g)}" stroke="#1c2440"/><text x="0" y="${y(g) + 3}">${g * 100}%</text>`).join("");
  const xt = [0, 15, 30, 45, 60, 75, 90].map((t) => `<text x="${x(t) - 6}" y="${H - 4}">${t}'</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" width="100%">${grid}${xt}<line x1="${x(45)}" x2="${x(45)}" y1="8" y2="${H - 18}" stroke="#334064" stroke-dasharray="3 3"/>
    ${line("p_draw", "#64748b")}${line("p_away", "#f59e0b")}${line("p_home", "#3b82f6")}</svg>
    <div class="note" style="text-align:center"><span style="color:var(--home)">■ Home</span> &nbsp; <span style="color:var(--draw)">■ Draw</span> &nbsp; <span style="color:var(--away)">■ Away</span></div>`;
}

function cmpRows(rows, fmtDefault = 1) {
  return rows.filter(([, h, a]) => h != null && a != null).map(([lab, h, a, hi = true, fmt = fmtDefault]) => {
    const mx = Math.max(Math.abs(h), Math.abs(a), 1e-9);
    const hb = hi ? h > a : h < a, ab = hi ? a > h : a < h;
    return `<div class="cmp"><div class="v">${(+h).toFixed(fmt)}</div><div class="bar l"><i style="width:${(100 * Math.abs(h) / mx).toFixed(0)}%;background:${hb || h === a ? "var(--home)" : "#334064"}"></i></div>
      <div class="lab">${esc(lab)}</div><div class="bar"><i style="width:${(100 * Math.abs(a) / mx).toFixed(0)}%;background:${ab || h === a ? "var(--away)" : "#334064"}"></i></div><div class="v r">${(+a).toFixed(fmt)}</div></div>`;
  }).join("");
}

function tabLive(m, L, lp) {
  if (!L) return `<div class="empty">Not live yet.</div>`;
  const snaps = api.getSnaps(L.id);
  const H = L.home || {}, A = L.away || {};
  const d = (now, pre) => (pre == null ? "" : `<span class="${now >= pre ? "up" : "down"}">${now >= pre ? "▲" : "▼"} ${Math.abs(100 * (now - pre)).toFixed(0)}</span> vs pre-match`);
  let html = `<h3>Who has the upper hand?</h3><div class="gauge"><i style="left:${(100 * lp.upper_hand).toFixed(1)}%"></i></div>
    <div class="plabels"><span>${esc(m ? m.home : L.homeName)}</span><span>${(100 * lp.upper_hand).toFixed(0)}% of the goal threat from here</span><span>${esc(m ? m.away : L.awayName)}</span></div>`;
  html += tiles([["Home win", pct(lp.p_home), d(lp.p_home, m?.p.home)], ["Draw", pct(lp.p_draw), d(lp.p_draw, m?.p.draw)], ["Away win", pct(lp.p_away), d(lp.p_away, m?.p.away)],
    ["Next goal: home", pct(lp.next_goal.home), ""], ["Next goal: away", pct(lp.next_goal.away), ""], ["No more goals", pct(lp.next_goal.none), ""],
    ["Over 2.5 (total)", pct(lp.p_over25), `fair ${fair(lp.p_over25)}`], ["BTTS", pct(lp.p_btts), `fair ${fair(lp.p_btts)}`],
    ["Expected final", `${n2(lp.expected_final.home, 1)}–${n2(lp.expected_final.away, 1)}`, `most likely ${lp.top_scores[0][0]}`]]);
  html += `<h3>Win probability</h3>${probChart(m, snaps)}`;
  if (lp.factors.length) html += `<h3>What's moving the prediction</h3><div class="list factors">${lp.factors.map(([t, h, a]) =>
    `<div class="li"><div class="grow">${esc(t)}</div><div class="r"><span class="${h >= 0 ? "up" : "down"}">H ${h >= 0 ? "+" : ""}${h}%</span> · <span class="${a >= 0 ? "up" : "down"}">A ${a >= 0 ? "+" : ""}${a}%</span></div></div>`).join("")}</div>
    <p class="note">How much each team's expected goals for the rest of the match have changed.</p>`;
  if (L.hasStats) {
    html += `<h3>Match stats</h3>` + cmpRows([["Possession %", H.possession, A.possession], ["xG", H.xg, A.xg], ["Shots", H.shots, A.shots], ["On target", H.sot, A.sot],
      ["In the box", H.shots_in_box, A.shots_in_box], ["Corners", H.corners, A.corners], ["Fouls", H.fouls, A.fouls, false],
      ["Yellow cards", H.yellows, A.yellows, false], ["Red cards", H.reds, A.reds, false]].map(([l, h, a, hi = true]) => [l, h, a, hi, l === "xG" ? 2 : 0]), 0);
  } else html += `<p class="note">Detailed stats load when you open the match (1 API call per refresh).</p>`;
  if (L.events?.length) {
    const ico = (e) => e.type === "Goal" ? "⚽" : e.type === "Card" ? (/Red/.test(e.detail) ? "🟥" : "🟨") : e.type === "subst" ? "🔁" : e.type === "Var" ? "📺" : "•";
    html += `<h3>Events</h3><div class="list">${[...L.events].sort((a, b) => b.minute - a.minute).map((e) => `<div class="li ev"><span class="ico">${ico(e)}</span><span class="muted" style="width:44px">${esc(e.label)}</span><div class="grow">${esc(e.player || "")} <span class="muted">${esc(e.detail || "")}</span></div><span class="muted">${e.side === "home" ? "H" : "A"}</span></div>`).join("")}</div>`;
  }
  const s = api.getSettings();
  html += `<p class="note">Refreshes every ${s.refreshSec}s while open.${api.quota.remaining != null ? ` ${api.quota.remaining} API calls left today.` : ""} <a href="#" data-act="reload-detail" style="color:var(--green)">Refresh now</a></p>`;
  return html;
}

function tabOverview(m) {
  let html = tiles([["Over 2.5", pct(m.p.over25), `fair ${fair(m.p.over25)}`], ["BTTS", pct(m.p.btts), `fair ${fair(m.p.btts)}`],
    ["Exp. cards", n2(m.cards?.expected, 1), `league ${n2(m.cards?.league_avg, 1)}`], ["Most likely", esc(m.top_scores?.[0]?.[0] || "–"), pct(m.top_scores?.[0]?.[1])]]);
  html += `<h3>Model vs bookmakers</h3><div class="list">` + [["Home", "home"], ["Draw", "draw"], ["Away", "away"], ["Over 2.5", "over25"]].map(([l, k]) =>
    `<div class="li"><div style="width:70px">${l}</div><div class="grow"><div class="pbar"><i style="width:${(100 * (m.p[k] || 0)).toFixed(0)}%;background:var(--green)"></i></div>
     <div class="pbar" style="margin-top:3px"><i style="width:${(100 * (m.market?.[k] || 0)).toFixed(0)}%;background:#475569"></i></div></div>
     <div class="r" style="width:84px"><b>${pct(m.p[k])}</b> <span class="muted">${pct(m.market?.[k])}</span></div></div>`).join("") + `</div>
     <p class="note"><span style="color:var(--green)">■</span> model (blended with market) &nbsp; <span style="color:#475569">■</span> bookmakers, margin removed</p>`;
  html += `<h3>Correct score</h3><div class="grid-scores">${(m.top_scores || []).map(([s, p]) => `<div class="tile"><div class="k">${s}</div><div class="v">${pct(p)}</div><div class="s">fair ${fair(p)}</div></div>`).join("")}</div>`;
  const scorers = [...(m.players_home?.players || []).map((p) => ({ ...p, t: m.home })), ...(m.players_away?.players || []).map((p) => ({ ...p, t: m.away }))]
    .sort((a, b) => b.p_score - a.p_score).slice(0, 4);
  if (scorers.length) html += `<h3>Most likely scorers</h3>` + tiles(scorers.map((p) => [`${p.name} (${p.t})`, pct(p.p_score), `fair ${fair(p.p_score)}`]));
  return html;
}

function playerList(team, blk) {
  if (!blk) return `<h3>${esc(team)}</h3><p class="note">No player data for this team. Premier League players come from Fantasy Premier League; other leagues need an API-Football key on the GitHub side (see README).</p>`;
  let html = `<h3>${esc(team)}</h3>`;
  if (blk.missing_attack > 0.1) html += `<div class="banner warn">⚠️ ${(100 * blk.missing_attack).toFixed(0)}% of the usual attacking output is missing or doubtful.</div>`;
  html += `<div class="list">` + blk.players.map((p) => `<div class="li"><div class="grow"><b>${esc(p.name)}</b> <span class="muted">${p.pos} · ${Math.round(p.exp_min)} min${p.status ? " · " + esc(p.status) : ""}</span></div>
    <div class="r" style="width:120px"><div>⚽ ${pct(p.p_score)} <span class="minibar"><i style="width:${Math.min(100, 200 * p.p_score)}%"></i></span></div>
    <div class="muted">🅰️ ${pct(p.p_assist)} · 🟨 ${pct(p.p_card)}</div></div></div>`).join("") + `</div>`;
  if (blk.out?.length) html += `<p class="note"><b>Out / doubtful:</b> ${blk.out.map((o) => `${esc(o.name)} ${esc(o.status)}${o.news ? ` (${esc(o.news)})` : ""}`).join(" · ")}</p>`;
  return html;
}
const tabPlayers = (m) => playerList(m.home, m.players_home) + playerList(m.away, m.players_away) + `<p class="note">Chance to score / assist / be booked in this match, based on each player's share of their team's attack and the predicted goals.</p>`;

function tabCards(m) {
  const c = m.cards || {};
  let html = tiles([["Expected cards", n2(c.expected, 1), `league ${n2(c.league_avg, 1)}`], ...[3.5, 4.5, 5.5].map((l) => [`Over ${l}`, pct(c[`over${l}`]), `fair ${fair(c[`over${l}`])} · under ${fair(1 - c[`over${l}`])}`])]);
  if (m.ref) {
    const r = m.ref;
    html += `<h3>Referee: ${esc(r.name)}</h3>` + tiles([["Games", r.games], ["Cards / game", n2(r.cards_pg)], ["Card index", Math.round(r.card_index), "100 = league avg"], ["Home win", `${Math.round(r.home_win_pct)}%`]]);
    html += `<div class="list">${r.recent.map((g) => `<div class="li"><span class="muted" style="width:76px">${g.date}</span><div class="grow">${esc(g.match)}</div><span>${g.score}</span><span class="r">🟨 ${g.cards}</span></div>`).join("")}</div>`;
  } else html += `<p class="note">Referee not appointed yet, so the forecast uses an average referee.</p>`;
  const bk = [...(m.players_home?.players || []), ...(m.players_away?.players || [])].sort((a, b) => b.p_card - a.p_card).slice(0, 4);
  if (bk.length) html += `<h3>Most likely to be booked</h3>` + tiles(bk.map((p) => [p.name, pct(p.p_card), `fair ${fair(p.p_card)}`]));
  return html + `<p class="note">No card odds in the free data: compare the fair odds with your bookmaker's.</p>`;
}

function tabForm(m) {
  const h = m.home_team?.stats || {}, a = m.away_team?.stats || {};
  let html = `<p class="note">Last 10 games. <span style="color:var(--home)">■ ${esc(m.home)}</span> <span style="color:var(--away)">■ ${esc(m.away)}</span></p>`;
  html += cmpRows([["Points / game", h.ppg, a.ppg], ["PPG home / away", h.ppg_venue, a.ppg_venue], ["Goals scored", h.gf, a.gf], ["Goals conceded", h.ga, a.ga, false],
    ["Shots", h.shots, a.shots], ["On target", h.sot, a.sot], ["On target against", h.sot_against, a.sot_against, false], ["Corners", h.corners, a.corners],
    ["Fouls", h.fouls, a.fouls, false], ["Cards", h.cards, a.cards, false]], 2);
  for (const [name, t] of [[m.home, m.home_team], [m.away, m.away_team]]) {
    html += `<h3>${esc(name)}</h3><div class="list">${(t?.recent || []).map((r) => `<div class="li"><span class="muted" style="width:76px">${r.date.slice(5)}</span><span class="muted">${r.venue}</span><div class="grow">${esc(r.opp)}</div><b>${r.gf}-${r.ga}</b><span class="pill ${r.result}">${r.result}</span></div>`).join("")}</div>`;
  }
  return html;
}
function tabH2H(m) {
  const h = m.h2h;
  if (!h) return `<div class="empty">No meetings in the data.</div>`;
  return tiles([[`${m.home} wins`, h.home_wins], ["Draws", h.draws], [`${m.away} wins`, h.away_wins], ["Goals / game", n2(h.goals_pg), `over 2.5: ${Math.round(h.over25_pct)}%`], ["BTTS", `${Math.round(h.btts_pct)}%`], ["Cards / game", n2(h.cards_pg, 1)]])
    + `<div class="list">${h.games.map((g) => `<div class="li"><span class="muted" style="width:84px">${g.date}</span><div class="grow">${esc(g.home)} <b>${g.score}</b> ${esc(g.away)}</div></div>`).join("")}</div>`;
}
function tabOdds(m) {
  const s = api.getSettings();
  return `<div class="list">` + edgesFor(m).map((e) => `<div class="li"><div class="grow"><b>${e.label}</b><div class="muted">model ${pct(e.p)} · fair ${fair(e.p)}</div></div>
    <div class="r"><div>${e.odds ? n2(e.odds) : "–"}</div><div class="${e.edge > 0 ? "up" : "down"}">${e.edge == null ? "" : `${e.edge > 0 ? "+" : ""}${(100 * e.edge).toFixed(1)}%`}${e.edge >= s.minEdge && e.odds <= s.maxOdds ? " ★" : ""}</div></div></div>`).join("") + `</div>
    <p class="note">Bookmaker odds from the last prediction run. ★ = edge of at least ${Math.round(s.minEdge * 100)}% (change it on the Value tab).</p>`;
}

async function viewMatch(id, fixtureId) {
  clearTimers();
  let m = id ? S.data?.matches.find((x) => x.id === id) : null;
  let L = fixtureId ? S.live.find((x) => String(x.id) === String(fixtureId)) : m ? liveFor(m) : null;
  if (!m && L) m = api.findPrediction(S.data, L);
  if (!m && !L && fixtureId) { try { L = await api.fixtureDetail(fixtureId); } catch (e) { return `<div class="banner err">${esc(e.message)}</div>`; } }
  if (!m && !L) return `<a class="back" href="#/">← Matches</a><div class="empty">Match not found. It may have finished.</div>`;
  const key = m?.id || `L${L.id}`;
  const tabs = [...(L ? ["Live"] : []), ...(m ? ["Overview", "Players", "Cards", "Form", "H2H", "Odds"] : [])];
  const cur = tabs.includes(S.tab[key]) ? S.tab[key] : tabs[0];

  const render = () => {
    const det = L ? (S.details[L.id] || L) : null;
    let lp = null;
    if (det && (isLive(det) || det.status === "FT")) {
      lp = liveProbs(m, det);
      if (isLive(det)) api.addSnap(det.id, { minute: det.minute, p_home: lp.p_home, p_draw: lp.p_draw, p_away: lp.p_away,
        home: { shots: det.home.shots, sot: det.home.sot, xg: det.home.xg }, away: { shots: det.away.shots, sot: det.away.sot, xg: det.away.xg } });
    }
    const t = S.tab[key] && tabs.includes(S.tab[key]) ? S.tab[key] : cur;
    const body = t === "Live" ? tabLive(m, det, lp || liveProbs(m, det)) : t === "Overview" ? tabOverview(m) : t === "Players" ? tabPlayers(m) :
      t === "Cards" ? tabCards(m) : t === "Form" ? tabForm(m) : t === "H2H" ? tabH2H(m) : tabOdds(m);
    return `<a class="back" href="#/">← Matches</a>${hero(m, det, lp)}
      <div class="seg">${tabs.map((x) => `<button class="${x === t ? "on" : ""}" data-tab="${x}" data-key="${esc(key)}">${x === "Live" ? '<span class="livedot"></span>' : ""}${x}</button>`).join("")}</div>${body}`;
  };

  const myHash = location.hash;
  const fetchDetail = async () => {
    if (!L) return;
    try { S.details[L.id] = await api.fixtureDetail(L.id); } catch (e) { toast(e.message); }
    if (location.hash === myHash) {
      const y = window.scrollY; $view.innerHTML = render(); window.scrollTo(0, y); renderTop();
    }
  };
  S.rerender = () => { const y = window.scrollY; $view.innerHTML = render(); window.scrollTo(0, y); };
  S.fetchDetail = fetchDetail;
  if (L && isLive(L)) {
    fetchDetail();
    S.timers.push(setInterval(fetchDetail, Math.max(30, api.getSettings().refreshSec) * 1000));
  }
  return render();
}

// ---------------- settings
async function viewSettings() {
  const s = api.getSettings();
  const ver = await api.appVersion();
  const q = JSON.parse(localStorage.getItem("quota") || "null");
  return `<h2>Settings</h2>
  <div class="section"><h3>🔴 Live stats (API-Football)</h3>
    <p class="note">Free key at dashboard.api-football.com: 100 calls a day. Each live refresh of an open match uses 1 call.</p>
    <div class="field"><label>API key</label><input type="password" autocomplete="off" placeholder="Paste your key" value="${esc(s.apiKey)}" data-set="apiKey"></div>
    <button class="btn sec" data-act="test-key">Test key</button><div id="keyres" class="note" style="margin-top:6px">${q ? `Last seen: ${q.remaining} calls left today` : ""}</div>
    <div class="field"><label>Leagues to follow live (API-Football ids: 39 Premier League, 40 Championship, 41 League One…)</label><input value="${esc(s.leagues)}" data-set="leagues"></div>
    <div class="field"><label>Auto-refresh while watching a match</label><select data-set="refreshSec">${[60, 90, 120, 180, 300].map((v) => `<option value="${v}" ${+s.refreshSec === v ? "selected" : ""}>Every ${v < 120 ? v + " seconds" : v / 60 + " minutes"} (~${Math.round(5400 / v)} calls per match)</option>`).join("")}</select></div>
    <label class="toggle"><span>Demo live match<br><span class="note">Simulated game at 1 minute per 10 seconds: no key needed</span></span><input type="checkbox" ${s.demo ? "checked" : ""} data-set="demo"></label>
    ${s.demo ? `<button class="btn sec" data-act="restart-demo">Restart demo match</button>` : ""}
  </div>
  <div class="section"><h3>📊 Predictions</h3>
    <p class="note">Made by the model on GitHub Actions, about 3 times a day. ${S.data ? `Last update: ${ago(S.data.generated_at)}, ${S.data.matches.length} matches.` : ""}</p>
    <button class="btn sec" data-act="reload-data">Reload predictions</button>
    <div id="runinfo" class="note" style="margin-top:8px">Checking the last GitHub run…</div>
    <div class="field"><label>GitHub token (only needed to start a new prediction run from the phone)</label><input type="password" autocomplete="off" placeholder="github_pat_…" value="${esc(s.ghToken)}" data-set="ghToken"></div>
    <button class="btn sec" data-act="run-data">Run predictions now on GitHub</button>
    <button class="btn sec" data-act="run-backtest">Run predictions + backtest (slower)</button>
    <div class="field"><label>Data URL</label><input value="${esc(s.dataUrl)}" data-set="dataUrl"></div>
  </div>
  <div class="section"><h3>⬆️ App updates</h3>
    <p class="note">This app: version ${esc(ver.version)}. New versions are published as GitHub Releases on ${esc(s.repo)}.</p>
    <button class="btn" data-act="check-update">Check for updates</button><div id="updres" class="note" style="margin-top:8px"></div>
  </div>
  <div class="section"><h3>About</h3><p class="note">Predictions are probabilities, not certainties. The backtest shows how the model did against bookmakers in past seasons. Only bet what you can afford to lose.</p></div>`;
}
async function afterSettings() {
  const el = document.getElementById("runinfo");
  try {
    const run = await api.lastDataRun();
    if (el) el.innerHTML = run ? `Last GitHub run: <b>${esc(run.conclusion || run.status)}</b>, ${ago(run.updated)}. <a href="#" data-act="open" data-url="${esc(run.url)}" style="color:var(--green)">Open</a>` : "No GitHub runs yet.";
  } catch { if (el) el.textContent = ""; }
}

// ------------------------------------------------------------------ router
async function route() {
  clearTimers();
  S.rerender = null;
  const h = location.hash || "#/";
  const tab = h.startsWith("#/live") || h.startsWith("#/l/") ? "live" : h.startsWith("#/value") ? "value" : h.startsWith("#/settings") ? "settings" : "matches";
  document.querySelectorAll("nav#tabs a").forEach((a) => a.classList.toggle("on", a.dataset.tab === tab));
  let html;
  if (h.startsWith("#/m/")) html = await viewMatch(decodeURIComponent(h.slice(4)), null);
  else if (h.startsWith("#/l/")) html = await viewMatch(null, h.slice(4));
  else if (h.startsWith("#/live")) {
    html = viewLive();
    S.timers.push(setInterval(async () => { await refreshLive(); if (location.hash.startsWith("#/live")) { $view.innerHTML = viewLive(); renderTop(); } }, Math.max(30, api.getSettings().refreshSec) * 1000));
  } else if (h.startsWith("#/value")) html = viewValue();
  else if (h.startsWith("#/settings")) html = await viewSettings();
  else {
    html = viewMatches();
    S.timers.push(setInterval(async () => { await refreshLive(); if ((location.hash || "#/") === "#/") { const y = scrollY; $view.innerHTML = viewMatches(); scrollTo(0, y); } }, 5 * 60 * 1000));
  }
  $view.innerHTML = html;
  if (!h.startsWith("#/m/") && !h.startsWith("#/l/")) window.scrollTo(0, 0);
  if (h.startsWith("#/settings")) afterSettings();
}

// ------------------------------------------------------------------ events
$view.addEventListener("click", async (ev) => {
  const t = ev.target.closest("[data-act],[data-tab]");
  if (!t) return;
  if (t.dataset.tab && t.dataset.key) { S.tab[t.dataset.key] = t.dataset.tab; S.rerender && S.rerender(); return; }
  ev.preventDefault();
  const act = t.dataset.act;
  try {
    if (act === "install" && S.update?.rel?.url) api.openExternal(S.update.rel.url);
    if (act === "reload-live") { await refreshLive(); $view.innerHTML = viewLive(); renderTop(); }
    if (act === "reload-detail" && S.fetchDetail) { await S.fetchDetail(); toast("Updated"); }
    if (act === "reload-data") { await loadData(true); toast(S.loadErr ? "Couldn't load: " + S.loadErr : "Predictions reloaded"); route(); }
    if (act === "test-key") {
      const r = await api.apiStatus();
      const req = r.requests || {}, sub = r.subscription || {};
      document.getElementById("keyres").innerHTML = `<span class="up">✓ Key works</span> · plan ${esc(sub.plan || "?")} · ${req.current ?? "?"}/${req.limit_day ?? "?"} calls used today`;
      renderTop();
    }
    if (act === "restart-demo") { api.restartDemo(); await refreshLive(); toast("Demo match restarted"); }
    if (act === "run-data" || act === "run-backtest") { await api.triggerDataRefresh(act === "run-backtest"); toast("Started on GitHub. New predictions in ~5–15 minutes."); setTimeout(afterSettings, 4000); }
    if (act === "check-update") {
      const el = document.getElementById("updres"); el.textContent = "Checking…";
      S.update = await api.checkForUpdate();
      if (!S.update.rel) el.textContent = "No releases published yet.";
      else if (S.update.available) el.innerHTML = `New version <b>${esc(S.update.rel.tag)}</b> available. <button class="btn" data-act="install">Download & install</button><span class="note">Android will ask to allow installs from this source the first time.</span>`;
      else el.textContent = `You're up to date (${S.update.rel.tag}).`;
    }
    if (act === "open") api.openExternal(t.dataset.url);
  } catch (e) {
    toast(e.message || String(e));
    if (act === "test-key") document.getElementById("keyres").innerHTML = `<span class="down">✗ ${esc(e.message)}</span>`;
  }
});
$view.addEventListener("change", async (ev) => {
  const t = ev.target.closest("[data-set]");
  if (!t) return;
  const s = api.getSettings();
  const k = t.dataset.set;
  let v = t.type === "checkbox" ? t.checked : t.value;
  if (["refreshSec", "maxOdds"].includes(k)) v = +v;
  if (k === "minEdge") v = +v * 0.01;
  s[k] = typeof v === "string" ? v.trim() : v;
  api.saveSettings(s);
  if (k === "demo" || k === "apiKey" || k === "leagues") { await refreshLive(); route(); }
  else if (k === "minEdge" || k === "maxOdds") route();
  else toast("Saved");
});
$view.addEventListener("input", (ev) => { if (ev.target.dataset.set === "minEdge") { const b = document.getElementById("me"); if (b) b.textContent = ev.target.value + "%"; } });
window.addEventListener("hashchange", route);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && S.fetchDetail && location.hash.match(/#\/(m|l)\//)) S.fetchDetail(); });

// ------------------------------------------------------------------ start
(async function init() {
  await loadData(false);
  await route();
  refreshLive().then(() => { if (!location.hash || location.hash === "#/" || location.hash.startsWith("#/live")) route(); });
  const lastCheck = +localStorage.getItem("updCheck") || 0;
  if (Date.now() - lastCheck > 6 * 36e5) {
    try { S.update = await api.checkForUpdate(); localStorage.setItem("updCheck", Date.now()); if (S.update.available && (!location.hash || location.hash === "#/")) route(); } catch {}
  }
})();
