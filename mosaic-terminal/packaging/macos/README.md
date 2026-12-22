# Amon Sûl.app native preview

This independent macOS target uses Cocoa and the system WKWebView. It does not open Chrome, join a running Classic process, run a legacy updater, or access brokerage, account, or credentials. Its Cocoa app name and bundled icon are independent of the Classic app. Chrome is never used as a startup fallback. An HTTPS source can leave the Amon Sûl window only when clicked explicitly.

- Native bundle identifier: app.mosaic.amon-sul.
- User data: ~/Library/Application Support/Amon Sûl.
- Caches: ~/Library/Caches/app.mosaic.amon-sul.
- Log: ~/Library/Logs/Amon Sûl/startup.log.
- Loopback origin: 127.0.0.1:48871; a port conflict fails without opening another server.
- macOS target: 14+, separate arm64 and Intel builds on macOS runners. Each runner produces only its own native architecture.

On a Mac with Python 3.11–3.13 installed, from mosaic-terminal run:

```sh
bash packaging/macos/build.sh
```

This uses a disposable venv and creates a local dist/amon-sul output (or the AMON_OUT directory). It does not install an app globally or alter the Classic app. The resulting `.app` includes its Python runtime. The nested distribution ZIP preserves executable bits and bundle links. Before redistributing it, verify the architecture and the native smoke test:

```sh
python3 packaging/macos/native_smoke.py "dist/amon-sul/Amon Sûl.app"
```

The build is ad-hoc signed for loader integrity, not signed by an Apple Developer ID or notarized. macOS may block a downloaded preview under Gatekeeper. Do not bypass a system security warning; a signed and notarized build is needed for standard download-and-open distribution. No signing credentials are needed for the preview build.

The build workflow listens only on the dedicated preview branch. It uploads access-controlled Actions build artifacts, not GitHub releases, and reports native smoke failures rather than silently treating them as successes.
