// CONTRACT fixtures, not real runs: `mt read` and `mt screen` are being built by another
// worker. These follow the agreed output shape; replace with captured output when they ship.
export const READ = {
  headline: 'RISK-ON | VOL p42 | CURVE +22bp | S1 IN -12.0%',
  bullets: [
    { text: 'ctx: 2s10s +22bp', grade: 'context', area: 'rates', source_cmd: 'macro' },
    { text: 'vol skill +19% vs naive', grade: 'tested', area: 'vol', source_cmd: 'forecast QQQ' },
    { text: 'P(up) 50.8% vs base 62.2%', grade: 'no-edge', area: 'risk', source_cmd: 'forecast QQQ' },
    { text: 'LevFunds S&P net p95', grade: 'context', area: 'positioning', source_cmd: 'cftc' },
    { text: 'NFP 12-04 08:30', grade: 'context', area: 'events', source_cmd: 'cal' },
    { text: 'S1 exit -11.95%', grade: 'tested', area: 's1', source_cmd: 's1' },
    { text: 'odd grade', grade: 'weird', area: 'flow', source_cmd: 'x' },
  ],
  warnings: [] as string[],
  as_of: '2026-12-03',
  source: 'mt read (derived from other mt outputs)',
  retrieved_utc: '2026-12-04T13:50:00Z',
}

export const SCREEN = {
  as_of: '2026-12-03',
  universe_n: 100,
  skill: { tag: 'no-edge', ic: 0.012, icir: 0.08, spread_pct_yr: -0.4, p: 0.41, n_months: 240, survivorship_bias: true },
  rows: [
    { symbol: 'NVDA', name: 'NVIDIA', rank: 1, score: 1.84, factors: { mom12_1: 2.1, trend: 1.2, lowvol: -0.8, quality: 1.5, growth: 2.4, value: -1.1 }, price: 150.57, vol_ann_pct: 48.2, ret_1m_pct: 3.4, dd_pct: -8.1, warnings: [] as string[] },
    { symbol: 'AAPL', name: 'Apple', rank: 2, score: 0.92, factors: { mom12_1: 0.7, trend: 0.4, lowvol: 0.9, quality: 1.1, growth: 0.1, value: -0.3 }, price: 190.1, vol_ann_pct: 24.0, ret_1m_pct: -1.2, dd_pct: -4.0, warnings: ['thin history'] },
    { symbol: 'XYZ', name: 'Xyz', rank: 3, score: -1.1, factors: { mom12_1: -1.9, trend: -0.5, lowvol: 0, quality: null, growth: -0.2, value: 1.8 }, price: 12, vol_ann_pct: 61, ret_1m_pct: -9.9, dd_pct: -41.7, warnings: [] as string[] },
  ],
  warnings: [] as string[],
}
