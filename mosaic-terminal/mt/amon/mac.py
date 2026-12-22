"""The macOS app: Amon Sûl's own host inside the native Cocoa window that the first version already proved on real Macs."""
from mt.app import amon_sul as shell

from . import api

# Run inside the web view by the build's smoke test. No network or personal data is needed for this page.
SMOKE = """((phase) => {
  const h1 = document.querySelector('#main h1'), scene = document.querySelector('#main svg.scene');
  if (!document.title.includes('Amon Sûl') || !h1) return 'waiting';
  if (phase === 'content') return 'content';
  const tower = scene && scene.querySelector('.tower');
  return tower && scene.clientWidth > 200 && tower.getBBox().width > 20 && document.fonts.check('600 14px "Encode Sans"') ? 'atlas' : 'waiting';
})"""


def host(port, *, probe=lambda _: None):
    return api.running(port, probe=probe)


def main(argv=None):
    return shell.main(argv, host=host, window={"entry": "/", "smoke_fragment": "#/watch", "smoke_script": SMOKE})
