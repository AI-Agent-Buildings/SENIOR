// ===================== Adaptive anchor (online back-test of candidate forecasters) =====================
// For the requested lead time, every candidate forecaster is re-run at the W most recent past origins whose
// outcome is already known (using only the data available at each origin). The candidate with the lowest
// recent MAE becomes the numeric anchor; its MAE also sets the band within which the Forecast Agent may adjust it.
// Requires the shared helpers (normalizeRows, localParts, dayTypeOf, mean, ...).
const ANCHOR_W = 20, ANCHOR_MIN_PTS = 5, ANCHOR_SPACING_H = 11, SEASONAL_LAG_H = 24, SEASONAL_TOL_H = 6;
const RIDGE_ALPHA = 1.0, TAU = { t: 48, h: 36 };
const CANDIDATES = ["persistence", "seasonal_naive", "monthly_climatology", "ridge_fourier", "climatology_core"];
const CANDIDATE_LABEL = {
  persistence: "persistence (last reading)", seasonal_naive: "seasonal naive (same time, previous day)",
  monthly_climatology: "monthly climatology", ridge_fourier: "Ridge regression on Fourier time features",
  climatology_core: "climatology core (month x hour + day type + decaying anomaly)",
};
const HOUR_MS = 3600000;

function idxAtOrBefore(rows, tsMs) {           // last index with ts <= tsMs (rows sorted), -1 if none
  let lo = 0, hi = rows.length - 1, ans = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (rows[m].ts.getTime() <= tsMs) { ans = m; lo = m + 1; } else hi = m - 1; }
  return ans;
}
function nearestIdx(rows, tsMs, end, tolMs) {   // nearest row to tsMs among rows[0..end], within tol
  const j = idxAtOrBefore(rows, tsMs);
  let best = -1, bd = Infinity;
  for (const k of [j, j + 1]) {
    if (k < 0 || k > end) continue;
    const d = Math.abs(rows[k].ts.getTime() - tsMs);
    if (d < bd) { bd = d; best = k; }
  }
  return bd <= tolMs ? best : -1;
}
function fourierRow(d) {                        // identical to the Ridge workflow (UTC calendar features)
  const hour = d.getUTCHours() + d.getUTCMinutes() / 60;
  const doy = (d.getTime() - Date.UTC(d.getUTCFullYear(), 0, 0)) / 86400000;
  const dow = ((d.getUTCDay() + 6) % 7) + hour / 24;
  const f = [];
  for (const k of [1, 2, 3]) { f.push(Math.sin(2 * Math.PI * k * hour / 24)); f.push(Math.cos(2 * Math.PI * k * hour / 24)); }
  for (const k of [1, 2, 3]) { f.push(Math.sin(2 * Math.PI * k * doy / 365.25)); f.push(Math.cos(2 * Math.PI * k * doy / 365.25)); }
  for (const k of [1, 2]) { f.push(Math.sin(2 * Math.PI * k * dow / 7)); f.push(Math.cos(2 * Math.PI * k * dow / 7)); }
  return f;
}
// One ascending sweep over rows[0..max(ends)] that snapshots, at every requested end index, the Ridge
// normal equations and the month / month x hour sums. Mathematically identical to refitting at each end.
function snapshots(rows, ends) {
  const want = [...new Set(ends)].sort((a, b) => a - b), snap = new Map();
  const P = 17, acc = { t: Array.from({ length: P }, () => new Array(P + 1).fill(0)), h: Array.from({ length: P }, () => new Array(P + 1).fill(0)) };
  const mh = { t: {}, h: {} }, mo = { t: {}, h: {} }, tot = { t: [0, 0], h: [0, 0] };
  let w = 0;
  for (let i = 0; i < rows.length && w < want.length; i++) {
    const r = rows[i], x = [1, ...fourierRow(r.ts)], cell = `${r.month}|${r.hour}`;
    for (const key of ["t", "h"]) {
      const A = acc[key], y = r[key];
      for (let a = 0; a < P; a++) { A[a][P] += x[a] * y; for (let b = a; b < P; b++) A[a][b] += x[a] * x[b]; }
      (mh[key][cell] = mh[key][cell] || [0, 0]); mh[key][cell][0] += y; mh[key][cell][1]++;
      (mo[key][r.month] = mo[key][r.month] || [0, 0]); mo[key][r.month][0] += y; mo[key][r.month][1]++;
      tot[key][0] += y; tot[key][1]++;
    }
    while (w < want.length && want[w] === i) {
      const s = {};
      for (const key of ["t", "h"]) {
        const M = acc[key].map(rw => rw.slice());
        for (let a = 0; a < P; a++) for (let b = 0; b < a; b++) M[a][b] = M[b][a];   // symmetric fill
        s[key] = { ridge: solveSym(M, RIDGE_ALPHA), mh: JSON.parse(JSON.stringify(mh[key])), mo: JSON.parse(JSON.stringify(mo[key])), tot: tot[key].slice() };
      }
      snap.set(i, s); w++;
    }
  }
  return snap;
}
function solveSym(A, alpha) {
  const P = A.length;
  for (let k = 1; k < P; k++) A[k][k] += alpha;
  for (let c = 0; c < P; c++) {
    let p = c; for (let r = c + 1; r < P; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
    if (Math.abs(A[p][c]) < 1e-12) return null;
    [A[c], A[p]] = [A[p], A[c]];
    for (let r = c + 1; r < P; r++) { const f = A[r][c] / A[c][c]; for (let k = c; k <= P; k++) A[r][k] -= f * A[c][k]; }
  }
  const beta = new Array(P).fill(0);
  for (let r = P - 1; r >= 0; r--) { let s = A[r][P]; for (let k = r + 1; k < P; k++) s -= A[r][k] * beta[k]; beta[r] = s / A[r][r]; }
  return beta;
}
function climFromSnap(rows, end, S) {
  const clim = (m, h) => { const c = S.mh[`${m}|${h}`]; if (c) return c[0] / c[1]; const o = S.mo[m]; return o ? o[0] / o[1] : S.tot[0] / S.tot[1]; };
  return clim;
}
function offsetsFor(rows, end, key, clim) {
  const acc = { workday: [0, 0], weekend: [0, 0], holiday: [0, 0], ramadan: [0, 0] };
  for (let i = 0; i <= end; i++) {
    const r = rows[i], res = r[key] - clim(r.month, r.hour);
    const g = acc[dayTypeOf(r)]; g[0] += res; g[1]++;
    if (r.ramadan === 1) { acc.ramadan[0] += res; acc.ramadan[1]++; }
  }
  const off = {}; for (const [k, v] of Object.entries(acc)) off[k] = v[1] >= 24 ? v[0] / v[1] : 0;
  return (r) => off[dayTypeOf(r)] + (r.ramadan ? off.ramadan : 0);
}
// All candidate forecasts for target time tgt (Date) made with rows[0..end]; info = calendar of the target
function candidateForecasts(rows, end, tgt, info, snap) {
  const S0 = (snap && snap.get(end)) || snapshots(rows, [end]).get(end);
  const out = {};
  for (const key of ["t", "h"]) {
    const S = S0[key], last = rows[end];
    const leadH = (tgt.getTime() - last.ts.getTime()) / HOUR_MS;
    const clim = climFromSnap(rows, end, S), offset = offsetsFor(rows, end, key, clim);
    const tp = localParts(tgt);
    const sIdx = nearestIdx(rows, tgt.getTime() - SEASONAL_LAG_H * HOUR_MS, end, SEASONAL_TOL_H * HOUR_MS);
    const anomLast = last[key] - (clim(last.month, last.hour) + offset(last));
    const mo = S.mo[tp.month];
    const xr = [1, ...fourierRow(tgt)];
    out[key] = {
      persistence: last[key],
      seasonal_naive: sIdx >= 0 ? rows[sIdx][key] : last[key],
      monthly_climatology: mo && mo[1] >= 5 ? mo[0] / mo[1] : S.tot[0] / S.tot[1],
      ridge_fourier: S.ridge ? xr.reduce((s, v, i) => s + v * S.ridge[i], 0) : NaN,
      climatology_core: clim(tp.month, tp.hour) + offset({ ...info, dow: tp.dow }) + anomLast * Math.exp(-leadH / TAU[key]),
    };
  }
  return out;
}
// Choose the anchor for a target `tgt` given readings strictly before it (rows[0..end])
function adaptiveAnchor(rows, end, tgt, info) {
  const leadMs = tgt.getTime() - rows[end].ts.getTime();
  const tol = Math.min(0.5 * HOUR_MS, 0.25 * leadMs);
  const origins = [];
  let lastPick = Infinity;
  for (let k = end; k >= 0 && origins.length < ANCHOR_W; k--) {
    const tk = rows[k].ts.getTime();
    if (tk + leadMs > rows[end].ts.getTime() + 1) continue;                  // outcome not yet known
    if (lastPick - tk < ANCHOR_SPACING_H * HOUR_MS) continue;                // keep origins >= 11 h apart
    const j = nearestIdx(rows, tk + leadMs, end, tol);
    if (j < 0) continue;
    origins.push([k, j]); lastPick = tk;
  }
  const errs = { t: {}, h: {} };
  for (const c of CANDIDATES) { errs.t[c] = []; errs.h[c] = []; }
  const snap = snapshots(rows, [...origins.map(o => o[0]), end]);
  for (const [k, j] of origins) {
    const p = candidateForecasts(rows, k, rows[j].ts, rows[j], snap);
    for (const key of ["t", "h"]) for (const c of CANDIDATES) {
      const e = Math.abs(p[key][c] - rows[j][key]); if (Number.isFinite(e)) errs[key][c].push(e);
    }
  }
  const now = candidateForecasts(rows, end, tgt, info, snap);
  const pick = {};
  for (const key of ["t", "h"]) {
    let best = "persistence", bestMae = Infinity;
    const maes = {};
    for (const c of CANDIDATES) {
      const e = errs[key][c]; maes[c] = e.length ? mean(e) : null;
      if (e.length >= ANCHOR_MIN_PTS && maes[c] < bestMae) { bestMae = maes[c]; best = c; }
    }
    pick[key] = { model: best, value: now[key][best], recent_mae: Number.isFinite(bestMae) ? bestMae : null,
                  backtest_points: errs[key][best].length, candidate_mae: maes, candidates: now[key] };
  }
  return { lead_hours: leadMs / HOUR_MS, origins: origins.length, t: pick.t, h: pick.h };
}
// ===================== end of adaptive anchor =====================


