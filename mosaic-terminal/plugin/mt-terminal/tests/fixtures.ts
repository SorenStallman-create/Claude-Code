// Trimmed copies of real `mt ... --json` output (2026-12-04), keys as mt prints them.
export const S1 = {
  as_of: '2026-12-03',
  state: 'IN',
  provisional: true,
  asif_differs: false,
  state_asif: 'IN',
  qqq_live: 672.16,
  levels: { close: 672.16, drop_to_exit_pct: -11.95, rise_to_reentry_pct: 2.43 },
  next_check: { date: '2026-12-31', due_now: false },
  data_check: { status: 'OK', message: 'DATA CHECK OK: closes agree within $0.015' },
  warnings: [] as string[],
}

const quote = (symbol: string, price: number, change_pct: number, market_state = 'pre', age_min = 5, warnings: string[] = []) => ({
  symbol,
  price,
  change_pct,
  market_state,
  age_min,
  warnings,
  as_of: '2026-12-03 21:00 UTC',
})

export const BAND = [quote('SPY', 739.18, 0.0433), quote('QQQ', 672.16, 0.8855), quote('^VIX', 20.05, 8.613, 'open', 15.1)]
export const WATCH = [...BAND, quote('NVDA', 150.57, -0.758)]

export const MACRO = {
  yields: [
    { tenor: '2y', yield: 4.86, chg_bp: 0 },
    { tenor: '10y', yield: 5.08, chg_bp: 1, as_of: '2026-12-03' },
  ],
  spreads: { '2s10s': { bp: 22, chg_bp: 1 } },
  markets: [{ key: 'vix', value: 20.0, chg_pct: 8.0 }],
  asof: '2026-12-04',
  stale: [] as string[],
  warnings: [] as string[],
}

export const CAL = {
  events: [
    { date: '2026-12-04', weekday: 'Fri', time_et: '08:30', title: 'Employment Situation', importance: 'high' },
    { date: '2026-12-08', weekday: 'Tue', time_et: '08:30', title: 'Productivity and Costs', importance: 'medium' },
  ],
  warnings: [] as string[],
}

export const ARMS = {
  available: true,
  start_date: '2026-11-02',
  latest_check: '2026-11-30',
  ledger_status: 'on schedule',
  arms: [
    { arm: 'A', state: 'IN', since_inception_pct: -5.44, qqq_since_inception_pct: -5.44, excess_vs_qqq_pt: 0, stale: false },
    { arm: 'B', state: 'IN', since_inception_pct: -7.19, qqq_since_inception_pct: -5.44, excess_vs_qqq_pt: -1.75, stale: false },
  ],
}

export const FORECAST = {
  symbol: 'QQQ',
  vol_ann_pct: 24.3,
  quantiles_pct: { p05: -9.1, p25: -3.0, p50: 0.8, p75: 4.2, p95: 9.6 },
  p_up_pct: 56,
  track_record: { vol_skill_pct: 12, coverage_90_pct: 88, direction_edge: 0.03, n: 48 },
  verdict: 'vol forecast has skill; direction no edge',
  warnings: [] as string[],
}
