/* Apply the saved layout before CSS so the first frame never uses the wrong rail or theme. */
try {
  const valid = ['cupertino','absolute','hud','tape','aurora','swiss','amber'];
  const theme = localStorage.getItem('vnext.theme');
  const root = document.documentElement;
  if (new URLSearchParams(location.search).get('replay') === '1') root.dataset.replay = 'true';
  if (valid.includes(theme)) root.dataset.theme = theme;
  if (localStorage.getItem('vnext.motion') === 'off' || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) root.dataset.quiet = 'true';
} catch { if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) document.documentElement.dataset.quiet = 'true'; }
