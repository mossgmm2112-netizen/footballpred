// In-play prediction engine.
//
// Starts from the pre-match expected goals and updates them during the game:
//   1. Time left      - goals still to come shrink as the clock runs (scoring rate rises late in games).
//   2. Score state    - trailing teams push and score a bit more; leading teams sit back a bit.
//   3. Red cards      - a team down to 10 scores ~30% less and concedes ~30% more.
//   4. Performance    - in-game xG (or shots on target / shots) vs what was expected so far,
//                       shrunk toward the pre-match view early on.
//   5. Possession     - a small tilt toward the side controlling the ball.
//   6. Momentum       - who has had the better of the last ~15 minutes (from app snapshots).
// The remaining goals are then modelled as Poisson and added to the current score.

const FULL = 94; // minutes incl. average stoppage time

// scoring intensity rises through a match: r(u) = 0.85 + 0.3 * u / FULL
function cumIntensity(t) {
  const u = Math.max(0, Math.min(FULL, t));
  return 0.85 * u + 0.15 * u * u / FULL;
}
export function remainingShare(minute) {
  return (cumIntensity(FULL) - cumIntensity(minute)) / cumIntensity(FULL);
}

function pois(k, l) {
  let p = Math.exp(-l);
  for (let i = 1; i <= k; i++) p *= l / i;
  return p;
}
const clip = (x, a, b) => Math.max(a, Math.min(b, x));

// Rough xG when the feed has no xG: a shot on target is worth ~0.30, other shots ~0.04
export function proxyXg(s) {
  if (s.xg != null && !isNaN(s.xg)) return s.xg;
  const sot = s.sot || 0, shots = Math.max(s.shots || 0, sot);
  return 0.30 * sot + 0.04 * (shots - sot);
}

/**
 * pre:  { xg_home, xg_away }                     pre-match expected goals for the full match
 * live: { minute, status, goals_home, goals_away,
 *         home: {xg, shots, sot, possession, reds}, away: {...} }
 * recent: optional { home: {...}, away: {...} } stats over the last ~15 minutes (deltas)
 */
export function inplay(pre, live, recent) {
  const done = ["FT", "AET", "PEN"].includes(live.status);
  const minute = live.status === "HT" ? 45 : clip(live.minute || 0, 0, FULL);
  const share = done ? 0 : remainingShare(minute);
  const played = 1 - remainingShare(minute);
  const gh = live.goals_home || 0, ga = live.goals_away || 0;
  const H = live.home || {}, A = live.away || {};
  const factors = [];
  let mh = 1, ma = 1;

  // 2. score state
  if (gh < ga) { mh *= 1.15; ma *= 0.92; factors.push(["Home chasing the game", +15, -8]); }
  if (ga < gh) { ma *= 1.15; mh *= 0.92; factors.push(["Away chasing the game", -8, +15]); }

  // 3. red cards
  const redDiff = (H.reds || 0) - (A.reds || 0);
  if (redDiff !== 0) {
    const k = Math.abs(redDiff);
    if (redDiff > 0) { mh *= 0.7 ** k; ma *= 1.3 ** k; factors.push([`Home down to ${11 - (H.reds || 0)} men`, -30 * k, +30 * k]); }
    else { ma *= 0.7 ** k; mh *= 1.3 ** k; factors.push([`Away down to ${11 - (A.reds || 0)} men`, +30 * k, -30 * k]); }
  }

  // 4. performance so far vs expectation (needs some minutes of evidence)
  if (minute >= 8 && (H.shots != null || H.xg != null)) {
    const expH = pre.xg_home * played, expA = pre.xg_away * played;
    const obsH = proxyXg(H), obsA = proxyXg(A);
    const K = 2.0; // prior weight: the pre-match view counts as two "games so far" of evidence
    const perfH = clip((obsH + K * expH) / ((1 + K) * expH || 1), 0.6, 1.8) ** 0.8;
    const perfA = clip((obsA + K * expA) / ((1 + K) * expA || 1), 0.6, 1.8) ** 0.8;
    mh *= perfH; ma *= perfA;
    const label = H.xg != null ? "xG" : "shots";
    if (Math.abs(perfH - 1) > 0.05 || Math.abs(perfA - 1) > 0.05)
      factors.push([`Chances so far (${label} ${obsH.toFixed(2)} v ${obsA.toFixed(2)})`, Math.round((perfH - 1) * 100), Math.round((perfA - 1) * 100)]);
  }

  // 5. possession tilt (weak signal, grows over the first 30 minutes)
  if (H.possession != null && minute > 0) {
    const tilt = (H.possession - 50) / 50 * Math.min(1, minute / 30);
    mh *= 1 + 0.15 * tilt; ma *= 1 - 0.15 * tilt;
    if (Math.abs(tilt) > 0.1) factors.push([`Possession ${Math.round(H.possession)}% – ${Math.round(100 - H.possession)}%`, Math.round(15 * tilt), Math.round(-15 * tilt)]);
  }

  // 6. momentum over the last ~15 minutes
  if (recent && recent.home && recent.away) {
    const rh = proxyXg(recent.home), ra = proxyXg(recent.away);
    const tot = rh + ra;
    if (tot >= 0.15) {
      const sh = rh / tot - 0.5; // -0.5..0.5
      const w = clip(tot / 0.6, 0, 1) * 0.25;
      mh *= 1 + w * sh * 2; ma *= 1 - w * sh * 2;
      if (Math.abs(sh) > 0.15) factors.push([`Momentum: ${sh > 0 ? "home" : "away"} on top recently`, Math.round(100 * w * sh * 2), Math.round(-100 * w * sh * 2)]);
    }
  }

  mh = clip(mh, 0.25, 3); ma = clip(ma, 0.25, 3);
  const lh = pre.xg_home * share * mh, la = pre.xg_away * share * ma;

  // final score distribution = current score + remaining Poisson goals
  let ph = 0, pd = 0, pa = 0, pOver = 0, pBtts = 0;
  const N = 10;
  const scores = [];
  for (let i = 0; i <= N; i++) {
    const pi = pois(i, lh);
    for (let j = 0; j <= N; j++) {
      const p = pi * pois(j, la);
      const fh = gh + i, fa = ga + j;
      if (fh > fa) ph += p; else if (fh === fa) pd += p; else pa += p;
      if (fh + fa > 2.5) pOver += p;
      if (fh > 0 && fa > 0) pBtts += p;
      scores.push([`${fh}-${fa}`, p]);
    }
  }
  const tot = ph + pd + pa;
  const anyGoal = 1 - Math.exp(-(lh + la));
  scores.sort((a, b) => b[1] - a[1]);
  return {
    p_home: ph / tot, p_draw: pd / tot, p_away: pa / tot, p_over25: pOver / tot, p_btts: pBtts / tot,
    next_goal: { home: lh + la > 0 ? anyGoal * lh / (lh + la) : 0, away: lh + la > 0 ? anyGoal * la / (lh + la) : 0, none: 1 - anyGoal },
    remaining_xg: { home: lh, away: la },
    expected_final: { home: gh + lh, away: ga + la },
    upper_hand: lh + la > 0 ? lh / (lh + la) : 0.5,
    multipliers: { home: mh, away: ma },
    top_scores: scores.slice(0, 5),
    minute, factors,
  };
}
