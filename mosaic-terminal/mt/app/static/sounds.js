// Subtle UI sounds, synthesized with WebAudio (no files). Off switch: palette "Sound: toggle", the rail button, or Shift+M. Persisted. Silent under reduced-motion? No: sound is separate, but volume is low.
const KEY = 'mosaic.sound';
let on = true, ctx = null;
try { on = JSON.parse(localStorage.getItem(KEY)) !== false; } catch { /* default on */ }
const listeners = new Set();
const get = () => (ctx ||= new (window.AudioContext || window.webkitAudioContext)());
function tone(f, t0, dur, vol, type = 'sine', f2) {
  const c = get(), o = c.createOscillator(), g = c.createGain();
  o.type = type; o.frequency.setValueAtTime(f, c.currentTime + t0);
  if (f2) o.frequency.exponentialRampToValueAtTime(f2, c.currentTime + t0 + dur);
  g.gain.setValueAtTime(0.0001, c.currentTime + t0);
  g.gain.exponentialRampToValueAtTime(vol, c.currentTime + t0 + 0.006);
  g.gain.exponentialRampToValueAtTime(0.0001, c.currentTime + t0 + dur);
  o.connect(g).connect(c.destination); o.start(c.currentTime + t0); o.stop(c.currentTime + t0 + dur + 0.02);
}
const S = {
  tab: () => tone(1320, 0, 0.045, 0.035, 'triangle', 1100),            // soft tick
  open: () => { tone(660, 0, 0.07, 0.03); tone(990, 0.045, 0.09, 0.03); }, // palette open: rising pair
  close: () => tone(740, 0, 0.06, 0.025, 'sine', 520),
  ok: () => { tone(784, 0, 0.08, 0.035); tone(1175, 0.07, 0.14, 0.035); }, // saved / passed
  err: () => tone(220, 0, 0.14, 0.04, 'triangle', 170),
  key: () => tone(1800, 0, 0.02, 0.015, 'square'),
};
export const play = (n) => { if (!on) return; try { const c = get(); if (c.state === 'suspended') c.resume(); S[n]?.(); } catch { /* no audio */ } };
export const soundOn = () => on;
export const onSound = (f) => { listeners.add(f); return () => listeners.delete(f); };
export function setSound(v) { on = !!v; try { localStorage.setItem(KEY, JSON.stringify(on)); } catch { /* ignore */ } listeners.forEach((f) => f(on)); if (on) play('ok'); }
export const toggleSound = () => setSound(!on);
