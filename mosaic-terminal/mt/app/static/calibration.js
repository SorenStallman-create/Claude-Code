// Forecast view's Calibration panel for mt next (/api/next). A pure function of the response envelope, so the test suite can
// render it under node (tests/test_next.py). Interpolations go through html`` (escaped unless already markup); the tag, the
// sign and the words carry the meaning, never colour alone.
import { html, num, signed, clamp, notes, srcLine } from './util.js';

export function calibrationView(env) {
  const d = env.data || {};
  const tag = d.proven ? 'MEASURED' : 'UNPROVEN until ' + (d.target_days || 60) + ' scored days';
  const n = d.n_scored_days || 0, tgt = d.target_days || 60, pctDone = clamp((n / tgt) * 100, 0, 100);
  // html`` rather than string concatenation: signed() returns markup, which a plain string would show as text
  const icTxt = d.mean_ic == null ? '—' : html`${signed(d.mean_ic, 3)} ${d.mean_ic > 0 ? '(positive)' : d.mean_ic < 0 ? '(negative)' : '(zero)'}`;
  const tTxt = d.ic_t == null ? '' : ' · t ' + num(d.ic_t, 2);
  const hitTxt = d.hit_rate_pct == null ? '—' : num(d.hit_rate_pct, 1) + '%';
  if (!d.has_data) return { html: html`<div class="pending">No scored days yet</div><div class="sub dim" style="margin-top:6px">${d.message || ''}</div>${notes(d.warnings)}`, src: srcLine(env) };
  return { html: html`<div><span class="tag warn">${tag}</span></div>
      <div class="kv" style="margin-top:8px"><div class="lbl">Live hit rate</div><div class="v">${hitTxt} <span class="dim">top quintile beat median, ${d.hit_n || 0} name-days (50% = no skill)</span></div>
        <div class="lbl">Rank IC</div><div class="v">${icTxt}${tTxt}</div>
        <div class="lbl">Days scored</div><div class="v">${n} of ${tgt} <span class="dim">· ${d.days_to_go} to go</span></div></div>
      <div class="cov" style="margin-top:6px" role="img" aria-label="${n} of ${tgt} days scored"><div class="t"></div><div class="ok" style="left:0;width:${pctDone}%"></div></div>
      <div class="sub" style="margin-top:8px">${d.verdict ? html`<b>${d.verdict}</b>` : html`Verdict withheld until ${tgt} scored days. Direction: no skill (base rate). Not tradeable after costs and tax.`}</div>
      <div style="margin-top:6px">${notes(d.warnings)}</div>`, src: srcLine(env) };
}
