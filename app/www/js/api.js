import { VERSION } from "./version.js";

// Data access: predictions (from GitHub), live stats (API-Football or demo), GitHub releases/workflows.

const REPO = "mossgmm2112-netizen/footballpred";
export const DEFAULTS = {
  repo: REPO,
  dataUrl: `https://raw.githubusercontent.com/${REPO}/data/app-data/predictions.json`,
  apiKey: "",          // API-Football key (free at dashboard.api-football.com)
  ghToken: "",         // optional GitHub token, only needed for "Refresh predictions now"
  leagues: "39,40",    // API-Football league ids to follow live (39 Premier League, 40 Championship)
  refreshSec: 120,
  demo: false,
  minEdge: 0.05,
  maxOdds: 6,
};

// ---------------------------------------------------------------- settings
export function getSettings() {
  try { return { ...DEFAULTS, ...JSON.parse(localStorage.getItem("settings") || "{}") }; }
  catch { return { ...DEFAULTS }; }
}
export function saveSettings(s) { localStorage.setItem("settings", JSON.stringify(s)); }

// ---------------------------------------------------------------- predictions
export async function loadPredictions(force = false) {
  const s = getSettings();
  try {
    const r = await fetch(`${s.dataUrl}${s.dataUrl.includes("?") ? "&" : "?"}t=${force ? Date.now() : Math.floor(Date.now() / 300000)}`);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json();
    localStorage.setItem("predictions", JSON.stringify(data));
    return { data, fromCache: false };
  } catch (e) {
    const cached = localStorage.getItem("predictions");
    if (cached) return { data: JSON.parse(cached), fromCache: true, error: String(e) };
    throw e;
  }
}

// ---------------------------------------------------------------- API-Football
export const quota = { remaining: null, limit: null };

async function apif(path, params = {}) {
  const s = getSettings();
  if (!s.apiKey) throw new Error("No API-Football key. Add one in Settings.");
  const qs = new URLSearchParams(params).toString();
  const r = await fetch(`https://v3.football.api-sports.io/${path}${qs ? "?" + qs : ""}`, { headers: { "x-apisports-key": s.apiKey } });
  const rem = r.headers.get("x-ratelimit-requests-remaining"), lim = r.headers.get("x-ratelimit-requests-limit");
  if (rem != null) { quota.remaining = +rem; quota.limit = lim != null ? +lim : quota.limit; localStorage.setItem("quota", JSON.stringify({ ...quota, at: Date.now() })); }
  if (!r.ok) throw new Error(`API-Football HTTP ${r.status}`);
  const js = await r.json();
  const errs = js.errors;
  if (errs && (Array.isArray(errs) ? errs.length : Object.keys(errs).length)) throw new Error(Object.values(errs).join("; "));
  return js;
}

export async function apiStatus() { return (await apif("status")).response; }

const num = (v) => (v == null || v === "" ? null : parseFloat(String(v).replace("%", "")));

export function parseFixture(fx) {
  const hid = fx.teams.home.id;
  const st = { home: {}, away: {} };
  for (const t of fx.statistics || []) {
    const side = t.team.id === hid ? "home" : "away";
    const get = (type) => num((t.statistics.find((x) => x.type === type) || {}).value);
    st[side] = {
      possession: get("Ball Possession"), shots: get("Total Shots"), sot: get("Shots on Goal"), shots_in_box: get("Shots insidebox"),
      corners: get("Corner Kicks"), fouls: get("Fouls"), yellows: get("Yellow Cards"), reds: get("Red Cards"), xg: get("expected_goals"),
      saves: get("Goalkeeper Saves"),
    };
  }
  const events = (fx.events || []).map((e) => ({
    minute: (e.time.elapsed || 0) + (e.time.extra ? e.time.extra / 100 : 0), label: `${e.time.elapsed}${e.time.extra ? "+" + e.time.extra : ""}'`,
    side: e.team.id === hid ? "home" : "away", type: e.type, detail: e.detail, player: e.player && e.player.name,
  }));
  for (const side of ["home", "away"]) {
    const reds = events.filter((e) => e.side === side && e.type === "Card" && /Red/.test(e.detail)).length;
    st[side].reds = Math.max(st[side].reds || 0, reds);
  }
  return {
    id: fx.fixture.id, league: fx.league.name, leagueId: fx.league.id, kickoff: fx.fixture.date,
    status: fx.fixture.status.short, minute: (fx.fixture.status.elapsed || 0) + (fx.fixture.status.extra || 0),
    homeName: fx.teams.home.name, awayName: fx.teams.away.name,
    goals_home: fx.goals.home ?? 0, goals_away: fx.goals.away ?? 0, home: st.home, away: st.away, events,
    hasStats: (fx.statistics || []).length > 0,
  };
}

export async function liveFixtures() {
  const s = getSettings();
  if (s.demo) return [demoFixture()];
  const ids = s.leagues.split(",").map((x) => x.trim()).filter(Boolean).join("-");
  const js = await apif("fixtures", ids ? { live: ids } : { live: "all" });
  return js.response.map(parseFixture);
}

export async function fixtureDetail(id) {
  if (String(id).startsWith("demo")) return demoFixture();
  const js = await apif("fixtures", { id });
  if (!js.response.length) throw new Error("Match not found");
  return parseFixture(js.response[0]);
}

// ---------------------------------------------------------------- demo live match (no key needed)
// Plays a simulated match at 1 game-minute every 10 seconds so you can see the live screen work.
let demoPre = { home: "Home FC", away: "Away FC", xg_home: 1.5, xg_away: 1.1 };
export function setDemoMatch(m) { if (m) demoPre = { home: m.home, away: m.away, xg_home: m.xg_home, xg_away: m.xg_away, id: m.id }; }
function rng(seed) { let x = seed >>> 0 || 1; return () => ((x = (x * 1664525 + 1013904223) >>> 0) / 4294967296); }
export function demoFixture() {
  let start = +localStorage.getItem("demoStart");
  if (!start) { start = Date.now(); localStorage.setItem("demoStart", start); }
  const elapsed = Math.floor((Date.now() - start) / 10000) % 110; // loops: 0..109
  const minute = Math.min(elapsed, 94);
  const status = elapsed >= 95 ? "FT" : minute === 45 ? "HT" : minute > 45 ? "2H" : "1H";
  const r = rng(Math.floor(start / 1000));
  const s = { home: { shots: 0, sot: 0, xg: 0, corners: 0, fouls: 0, yellows: 0, reds: 0 }, away: { shots: 0, sot: 0, xg: 0, corners: 0, fouls: 0, yellows: 0, reds: 0 } };
  let gh = 0, ga = 0, possH = 50;
  const events = [];
  const strengthH = 0.8 + r() * 0.8; // how well home "plays" this simulation
  for (let m = 1; m <= minute; m++) {
    for (const side of ["home", "away"]) {
      const base = (side === "home" ? demoPre.xg_home * strengthH : demoPre.xg_away * (2.0 - strengthH)) / 90;
      const t = s[side];
      if (r() < base * 8) { // a shot
        const q = 0.03 + r() * 0.25; t.shots++; t.xg += q;
        if (r() < 0.38) t.sot++;
        if (r() < q) { if (side === "home") gh++; else ga++; events.push({ minute: m, label: `${m}'`, side, type: "Goal", detail: "Normal Goal", player: side === "home" ? "Home striker" : "Away striker" }); }
      }
      if (r() < 0.06) t.corners++;
      if (r() < 0.12) t.fouls++;
      if (r() < 0.02) { t.yellows++; events.push({ minute: m, label: `${m}'`, side, type: "Card", detail: "Yellow Card", player: "Midfielder" }); }
      if (r() < 0.0015) { t.reds++; events.push({ minute: m, label: `${m}'`, side, type: "Card", detail: "Red Card", player: "Defender" }); }
    }
    possH = possH * 0.95 + (50 + (strengthH - 1.2) * 30 + (r() - 0.5) * 10) * 0.05;
  }
  s.home.possession = Math.round(possH); s.away.possession = 100 - Math.round(possH);
  s.home.xg = +s.home.xg.toFixed(2); s.away.xg = +s.away.xg.toFixed(2);
  return {
    id: "demo-" + start, league: "Demo", kickoff: new Date(start).toISOString(), status, minute,
    homeName: demoPre.home, awayName: demoPre.away, goals_home: gh, goals_away: ga, home: s.home, away: s.away,
    events: events.reverse(), hasStats: true, demo: true, predictionId: demoPre.id,
  };
}
export function restartDemo() { localStorage.removeItem("demoStart"); for (const k of Object.keys(localStorage)) if (k.startsWith("snap_demo")) localStorage.removeItem(k); }

// ---------------------------------------------------------------- match a live fixture to a prediction
const STOP = new Set(["fc", "afc", "cf", "the", "and", "&", "club", "football"]);
function norm(n) {
  return String(n || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9 ]/g, " ")
    .split(/\s+/).filter((w) => w && !STOP.has(w)).join(" ");
}
function sameTeam(a, b, aliases) {
  const A = norm(aliases[a] || a), B = norm(aliases[b] || b);
  if (A === B || A.includes(B) || B.includes(A)) return true;
  const ta = new Set(A.split(" ")), tb = new Set(B.split(" "));
  const inter = [...ta].filter((x) => tb.has(x)).length;
  return inter / Math.max(1, Math.min(ta.size, tb.size)) >= 0.5 && inter > 0;
}
export function findPrediction(data, live) {
  if (!data) return null;
  if (live.predictionId) return data.matches.find((m) => m.id === live.predictionId) || null;
  const al = data.aliases || {};
  const day = (iso) => new Date(iso).toISOString().slice(0, 10);
  return data.matches.find((m) => Math.abs(new Date(m.kickoff) - new Date(live.kickoff)) < 36e5 * 30 &&
    sameTeam(live.homeName, m.home, al) && sameTeam(live.awayName, m.away, al)) || null;
}

// ---------------------------------------------------------------- snapshots (for momentum + win-probability chart)
export function getSnaps(id) { try { return JSON.parse(localStorage.getItem("snap_" + id) || "[]"); } catch { return []; } }
export function addSnap(id, snap) {
  const snaps = getSnaps(id);
  if (!snaps.length || snaps[snaps.length - 1].minute !== snap.minute) snaps.push(snap);
  else snaps[snaps.length - 1] = snap;
  localStorage.setItem("snap_" + id, JSON.stringify(snaps.slice(-200)));
  return snaps;
}
export function recentDelta(snaps, live, window = 15) {
  const past = [...snaps].reverse().find((s) => s.minute <= live.minute - 10 && s.minute >= live.minute - window - 5);
  if (!past) return null;
  const d = (side) => ({
    shots: (live[side].shots || 0) - (past[side].shots || 0), sot: (live[side].sot || 0) - (past[side].sot || 0),
    xg: live[side].xg != null && past[side].xg != null ? live[side].xg - past[side].xg : null,
  });
  return { home: d("home"), away: d("away"), from: past.minute };
}

// ---------------------------------------------------------------- GitHub: app updates and data refresh
export async function appVersion() { return VERSION; }
export async function latestRelease() {
  const s = getSettings();
  const r = await fetch(`https://api.github.com/repos/${s.repo}/releases/latest`, { headers: { Accept: "application/vnd.github+json" } });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`GitHub HTTP ${r.status}`);
  const js = await r.json();
  const apk = (js.assets || []).find((a) => a.name.endsWith(".apk"));
  const code = parseInt((js.tag_name.match(/(\d+)$/) || [])[1] || "0", 10);
  return { tag: js.tag_name, code, url: apk && apk.browser_download_url, page: js.html_url, notes: js.body, date: js.published_at };
}
export async function checkForUpdate() {
  const [mine, rel] = await Promise.all([appVersion(), latestRelease()]);
  return { mine, rel, available: !!(rel && rel.url && rel.code > (mine.code || 0)) };
}
export async function triggerDataRefresh(backtest = false) {
  const s = getSettings();
  if (!s.ghToken) throw new Error("Add a GitHub token in Settings first.");
  const r = await fetch(`https://api.github.com/repos/${s.repo}/actions/workflows/data.yml/dispatches`, {
    method: "POST", headers: { Accept: "application/vnd.github+json", Authorization: `Bearer ${s.ghToken}`, "Content-Type": "application/json" },
    body: JSON.stringify({ ref: "main", inputs: { backtest: backtest ? "true" : "false" } }),
  });
  if (r.status !== 204) throw new Error(`GitHub HTTP ${r.status}: ${(await r.text()).slice(0, 200)}`);
}
export async function lastDataRun() {
  const s = getSettings();
  const r = await fetch(`https://api.github.com/repos/${s.repo}/actions/workflows/data.yml/runs?per_page=1`, { headers: { Accept: "application/vnd.github+json" } });
  if (!r.ok) return null;
  const run = (await r.json()).workflow_runs?.[0];
  return run ? { status: run.status, conclusion: run.conclusion, updated: run.updated_at, url: run.html_url } : null;
}

export function openExternal(url) {
  const Browser = window.Capacitor?.registerPlugin ? window.Capacitor.registerPlugin("Browser") : null;
  if (Browser && window.Capacitor.isNativePlatform?.()) return Browser.open({ url });
  window.open(url, "_blank");
}
