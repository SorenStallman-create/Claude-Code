// Made-up holdings for a first look. Purchase prices are the real closes on those days; the person is invented.
const p = (id, sym, shares, cost, bought, why = '', below = null) => ({ id, sym, shares, cost, bought, why, below, above: null });
export const SAMPLE = { v: 1, seen: null, rates: { short: 24, long: 15 }, positions: [
  p('sample01', 'VOO', 30, 470.01, '2024-03-15'), p('sample02', 'QQQ', 15, 446.18, '2025-04-10'),
  p('sample03', 'NVDA', 90, 178.07, '2026-01-20', 'Nobody else is close on AI chips, and Jensen runs it.', 150),
  p('sample04', 'AAPL', 20, 180.09, '2023-06-01'), p('sample05', 'AMD', 12, 207.69, '2026-01-12', 'Second source for AI chips. Out if they lose the data center.'),
  p('sample06', 'LMT', 8, 551.24, '2026-01-12'), p('sample07', 'KO', 40, 77.97, '2026-02-09', 'Boring on purpose.'), p('sample08', 'PLTR', 15, 156.1, '2025-09-08')] };
