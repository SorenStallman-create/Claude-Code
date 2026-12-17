// Geometric line icons, drawn for the Observatory shell. Icons supplement text, never replace financial state.
const paths = {
  home: '<path d="M2.8 8.4 8 3.8l5.2 4.6v4.5a.9.9 0 0 1-.9.9H3.7a.9.9 0 0 1-.9-.9Z"/><path d="M6.4 13.8v-3.6h3.2v3.6"/>',
  markets: '<path d="M2.5 3v10.5H14"/><path d="m4.2 10 3-3 2.1 1.7 3.7-4.5"/><circle cx="13" cy="4.2" r=".85" fill="currentColor" stroke="none"/>',
  map: '<circle cx="8" cy="8" r="5.7"/><path d="M2.3 8h11.4M8 2.3C4.9 5.3 4.9 10.7 8 13.7c3.1-3 3.1-8.4 0-11.4Z"/>',
  ideas: '<path d="M8 2.4c.5 3.2 2.4 5.1 5.6 5.6-3.2.5-5.1 2.4-5.6 5.6-.5-3.2-2.4-5.1-5.6-5.6C5.6 7.5 7.5 5.6 8 2.4Z"/>',
  track: '<path d="M3 13V8.8M8 13V4.8m5 8.2V3"/><circle cx="3" cy="6.7" r=".9" fill="currentColor" stroke="none"/><circle cx="8" cy="2.7" r=".9" fill="currentColor" stroke="none"/>',
  jump: '<circle cx="6.8" cy="6.8" r="3.7"/><path d="m9.5 9.5 3.4 3.4"/>',
  theme: '<path d="M3 3h10v10H3z"/><path d="M3 8h10M8 3v5m2.5 0V13"/>',
  return: '<path d="M12.8 3.5V8H3.5m3.2 3.2L3.5 8l3.2-3.2"/>',
  arrow: '<path d="M3.6 8h8.8m-3.7-3.8L12.4 8l-3.7 3.8"/>',
  external: '<path d="M5 4H3v9h9v-2m-4-7h5v5m0-5-5 5"/>',
};
export const icon = (id, size = 16) => paths[id] ? `<svg viewBox="0 0 16 16" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[id]}</svg>` : '';

