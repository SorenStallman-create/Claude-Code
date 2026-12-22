// vNext read-only Forecast data boundary. No feed calls, model fitting, or rendering.
const PRIMARY = ['p05', 'p25', 'p50', 'p75', 'p95'];
const FAN = ['p05', 'p10', 'p25', 'p50', 'p75', 'p90', 'p95'];
const RISK = ['volatility_ann_pct', 'drawdown_loss_pct'];
const LEVELS = [5, 25, 50, 75, 95];
const text = (x) => typeof x === 'string' && x.trim().length > 0;
const number = (x) => Number.isFinite(x);
const positive = (x) => number(x) && x > 0;
const percent = (x) => number(x) && x >= 0 && x <= 100;
const count = (x, min = 0) => Number.isInteger(x) && x >= min;
const warnings = (x) => Array.isArray(x) ? x.filter(text) : [];
const isoDate = (x) => {
  if (typeof x !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(x)) return false;
  const d = new Date(x + 'T00:00:00Z');
  return number(d.getTime()) && d.toISOString().slice(0, 10) === x;
};
const ordered = (xs, check) => xs.every((x, i) => check(x) && (!i || xs[i - 1] <= x));
const recordDate = (x, asOf, allowSame) => isoDate(x) && (allowSame ? x <= asOf : x < asOf);
const coverage = (a, b) => percent(a) && percent(b) && a >= b;
const sampleSource = (source) => /\b(mock|sample only|synthetic|fabricated|demo)\b/i.test(source);
const unavailable = (reason) => ({ status: 'unavailable', reason });

function checkedTrack(t, d) {
  if (!t || !count(t.n, 12) || (t.horizon_days != null && t.horizon_days !== d.horizon_days) ||
      (t.symbol != null && t.symbol !== d.symbol) || !coverage(t.coverage_90_pct, t.coverage_50_pct) ||
      !recordDate(t.first_origin, d.as_of, false) || !recordDate(t.last_origin, d.as_of, false) ||
      t.first_origin > t.last_origin) return null;
  const ci = t.vol_skill_ci_pct;
  const volOk = number(t.vol_skill_pct) && Array.isArray(ci) && ci.length === 2 && ordered(ci, number);
  return { n: t.n, first_origin: t.first_origin, last_origin: t.last_origin,
    coverage_90_pct: t.coverage_90_pct, coverage_50_pct: t.coverage_50_pct,
    vol_skill_pct: volOk ? t.vol_skill_pct : null, vol_skill_ci_pct: volOk ? [...ci] : null,
    vol_skill: volOk && t.vol_skill === true && ci[0] > 0 };
}

function checkedPriceRecord(r, d) {
  if (!r || d.horizon_days !== 21 || !count(r.n, 12) ||
      (r.horizon_days != null && r.horizon_days !== 21) ||
      (r.symbol != null && r.symbol !== d.symbol) ||
      !recordDate(r.as_of, d.as_of, true) || !coverage(r.cov90, r.cov50)) return null;
  return { n: r.n, as_of: r.as_of, cov90: r.cov90, cov50: r.cov50,
    label: Math.abs(r.cov90 - 90) <= 3 && Math.abs(r.cov50 - 50) <= 5 ? 'calibrated' : 'miscalibrated' };
}

export function validatedRisk(d) {
  const r = d?.risk_bands;
  if (!['QQQ', 'QLD'].includes(d?.symbol)) return unavailable('Risk bands are only available for QQQ and QLD.');
  if (!r || r.status !== 'experimental') return unavailable(text(r?.reason) ? r.reason : 'No risk-band estimate available.');
  if (r.symbol !== d.symbol || r.horizon_days !== d.horizon_days || r.as_of !== d.as_of ||
      (r.source != null && r.source !== d.source))
    return unavailable('Risk estimate has a different ticker, date, horizon or source.');
  if (r.method !== 'filtered_reference_v1' || r.scale_active !== false || r.trial_status !== 'unproven')
    return unavailable('The experimental calibration did not pass. An unscaled reference is not available here.');
  if (r.sample_only === true && d.sample_only !== true)
    return unavailable('Illustrative risk data withheld outside the sample.');
  if (d.sample_only === true && r.sample_only !== true)
    return unavailable('Risk data is not marked as part of the sample.');
  const basis = r.sample_only === true ? 'Fabricated sample closes; not exchange sessions' : 'adjusted closes';
  if (r.basis !== basis) return unavailable('The basis of the risk estimate is not verified.');
  for (const k of RISK) {
    const ok = k === 'drawdown_loss_pct' ? percent : (x) => number(x) && x >= 0;
    if (!ordered(PRIMARY.map((q) => r[k]?.[q]), ok))
      return unavailable('Risk estimates are incomplete, invalid or out of order.');
  }
  const n = count(r.n_origins) ? r.n_origins : 0;
  const reliability = {};
  for (const k of RISK) {
    const points = r.reliability?.[k];
    const valid = n >= 12 && Array.isArray(points) && points.length === LEVELS.length &&
      ordered(points.map((p) => p?.observed_pct), percent) &&
      points.every((p, i) => p?.nominal_pct === LEVELS[i] && percent(p.lo95_pct) &&
        percent(p.hi95_pct) && p.lo95_pct <= p.observed_pct && p.observed_pct <= p.hi95_pct);
    reliability[k] = valid ? points.map(({ nominal_pct, observed_pct, lo95_pct, hi95_pct }) =>
      ({ nominal_pct, observed_pct, lo95_pct, hi95_pct })) : [];
  }
  return { ...r, n_origins: n, reliability, warnings: warnings(r.warnings) };
}

export function validateForecast(env, symbol, h, { demo = false } = {}) {
  if (env?.ok !== true) throw new Error(text(env?.error) ? env.error : 'Forecast unavailable. No estimate shown.');
  const d = env.data;
  if (!text(symbol) || !count(h, 1) || h > 252 || d?.symbol !== symbol || d.horizon_days !== h)
    throw new Error('Forecast ticker or session horizon does not match this request.');
  if (!isoDate(d.as_of) || env.as_of !== d.as_of || !text(d.source) || env.source !== d.source)
    throw new Error('Forecast source or settled date could not be verified.');
  const sample = d.sample_only === true || env.sample_only === true;
  if (sample !== demo || (!sample && sampleSource(d.source)))
    throw new Error('Sample data is isolated from the real-data Forecast view.');
  if (sample && (d.symbol !== 'QQQ' || d.horizon_days !== 21))
    throw new Error('The sample is QQQ at 21 trading sessions, not a substitute for this request.');
  if (!positive(d.price)) throw new Error('The forecast starting close is invalid.');
  const q = PRIMARY.map((k) => d.quantiles?.[k]), qp = PRIMARY.map((k) => d.quantiles_pct?.[k]);
  if (!ordered(q, positive) || !ordered(qp, (x) => number(x) && x >= -100) ||
      !q.every((v, i) => Math.abs((v / d.price - 1) * 100 - qp[i]) <= 0.0075 + (1 + v / d.price) * 0.005 / d.price))
    throw new Error('Forecast price percentiles are incomplete or internally inconsistent.');
  const f = d.fan;
  if (!Array.isArray(f?.days) || f.days.length !== h || !f.days.every((v, i) => v === i + 1) ||
      !FAN.every((k) => Array.isArray(f[k]) && f[k].length === h && f[k].every(positive)) ||
      !f.days.every((_, i) => ordered(FAN.map((k) => f[k][i]), positive)) ||
      !PRIMARY.every((k, i) => Math.abs(f[k][h - 1] - q[i]) <= 0.000101))
    throw new Error('The forecast path is incomplete or does not match its ending price range.');

  const notes = [...new Set([...warnings(env.warnings), ...warnings(d.warnings)])];
  const archive = env.fixture === true || env.archive === true || d.archive === true || notes.some((w) => /^ARCHIVE ONLY\b/i.test(w));
  const offline = env.offline === true || positive(env.offline);
  const stale = env.stale === true || d.stale === true ||
    notes.some((w) => /^STALE\b/i.test(w)) || offline || archive;
  const state = sample ? 'sample' : archive ? 'archive' : offline ? 'offline' : stale ? 'stale' : 'settled';
  const out = { ...d, warnings: notes, sample_only: sample, stale, archive };
  out.track_record = checkedTrack(d.track_record, d);
  out.record = checkedPriceRecord(d.record ?? d.tested_band_record, d);
  // Historical volatility or coverage cannot promote a directional result.
  delete out.p_up_pct;
  delete out.base_rate_up_pct;
  out.verdict = 'Direction unproven';
  const hasVolSkill = out.track_record?.vol_skill && d.shown_policy?.vol === 'show';
  const tails = out.track_record;
  const hasCoverage = tails && Math.abs(tails.coverage_90_pct - 90) <= 3 && Math.abs(tails.coverage_50_pct - 50) <= 5;
  out.shown_policy = { vol: hasVolSkill ? 'show' : 'dim',
    tails: hasCoverage && d.shown_policy?.tails === 'show' ? 'show' : 'dim', direction: 'hide',
    reasons: { vol: hasVolSkill ? 'Historical volatility skill only' : 'No compatible demonstrated volatility record',
      tails: hasCoverage ? 'Historical price-band coverage only' : 'No compatible reliable price-band record',
      direction: 'No verified direction edge' } };
  if (out.useful) out.useful = { ...out.useful, direction: { edge: false } };
  if (!out.track_record || out.calibration?.horizon_days !== h || out.calibration?.n !== out.track_record.n) {
    out.calibration = null;
  } else {
    out.calibration = { ...out.calibration, reliability: { ...out.calibration.reliability } };
    delete out.calibration.reliability.p_up;
  }
  out.risk_bands = validatedRisk(out);
  return { ...env, as_of: d.as_of, source: d.source, data: out, sample_only: sample, stale, archive,
    freshness: { state, stale, offline, archive, sample }, warnings: notes };
}
