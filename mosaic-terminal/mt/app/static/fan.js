// Day zero belongs to the forecast. Only a close on that date can share its x coordinate.
export function fanSeries(d, bars) {
  const closes = new Map();
  const history = d.history || bars;  // real forecasts include same-provider, settled input closes
  for (const [i, date] of (history?.dates || []).entries()) {
    const price = history.close?.[i];
    if (/^\d{4}-\d\d-\d\d$/.test(date) && date <= d.as_of && Number.isFinite(price)) closes.set(date, price);
  }
  const origin = closes.get(d.as_of);
  closes.delete(d.as_of);
  const dates = [...closes.keys()].sort().slice(-Math.max(15, Math.round(d.horizon_days * 1.2)));
  const n = dates.length, f = d.fan;
  const xs = [...dates.map((_, i) => i - n), 0, ...f.days];
  const actual = [...dates.map((date) => closes.get(date)), origin ?? null, ...Array(f.days.length).fill(null)];
  const arr = (key) => [...Array(n).fill(null), d.price, ...f[key]];
  let warning = '';
  if (origin == null) {
    warning = n ? `History ends on ${dates[n - 1]}. No close for the forecast date ${d.as_of}.`
      : 'Price history unavailable. Showing the forecast alone.';
  } else if (origin.toFixed(2) !== d.price.toFixed(2)) {
    warning = `Starting prices differ on ${d.as_of}. Close ${origin.toFixed(2)}, forecast ${d.price.toFixed(2)}.`;
  }
  return { xs, dates, actual, arr, warning, hasHistory: n > 0 || origin != null };
}
