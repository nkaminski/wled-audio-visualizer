# `wled-audio-visualizer` — Agent Maintainer Guide (`AGENTS.md`)

This document defines the architecture, protocol invariants, coding standards, and verification workflow for AI agents maintaining or extending `wled-audio-visualizer`.

## 1. Project Scope & Independence

- **Standalone Repository**: This project (`wled-audio-visualizer`) is completely self-contained. Keep dependencies minimal and avoid coupling to external tools.
- **Minimal Stack**: Keep runtime dependencies strictly minimal (`quart`, `hypercorn`) on the backend and **Chart.js 4** (`https://cdn.jsdelivr.net/npm/chart.js@4/dist/chart.umd.min.js`) on the frontend. Keep static assets (`index.html`, `app.css`, `app.js`) under `src/wled_audio_visualizer/static/` and packaged via `[tool.setuptools.package-data]`.
- **Focused Feature Set**: V2 UDP Sound Sync only (no legacy V1), no simulator, and no terminal TUI unless explicitly requested.

## 2. Module Map

| Path | Responsibility |
| --- | --- |
| `src/wled_audio_visualizer/protocol.py` | WLED V2 (`00002`, 44B/40B) binary struct codecs, 16-bin GEQ Hz table (`FFT_BIN_SPECS`), non-finite float sanitization, and pitch/bin helpers. |
| `src/wled_audio_visualizer/listener.py` | Async IPv4 multicast (`239.0.0.1:11988`) / unicast UDP listener, `AudioTelemetryHub` ring buffer, PPS calculation, `frameCounter` drop tracking, and non-blocking subscriber fan-out. |
| `src/wled_audio_visualizer/web_ui.py` | Quart application serving static Chart.js assets, `/api/snapshot`, and `/api/ws` (WebSocket) with strict CSP headers. |
| `src/wled_audio_visualizer/cli.py` | CLI argument parser and Hypercorn ASGI entrypoint. |
| `src/wled_audio_visualizer/static/` | Externalized `index.html`, `app.css`, and Chart.js `app.js` dashboard assets. |
| `tests/test_protocol.py` | V2 binary codec, float sanitization, and frequency/pitch unit tests. |
| `tests/test_listener_and_web.py` | Live loopback UDP ingestion, drop tracking, Quart route/CSP, and WebSocket integration tests. |

## 3. WLED AudioReactive V2 Protocol Invariants

- **Default Transport**: IPv4 UDP multicast `239.0.0.1` on port `11988` (~50 Hz).
- **V2 Standard (`44` bytes, `<6s2BffBB16BHff`)**:
  - `0..5`: `b"00002\x00"` header
  - `6..7`: Q8.8 fixed-point `pressure[2]` (`int + frac / 256.0`)
  - `8..11`: `float32 sampleRaw`, `12..15`: `float32 sampleSmth`
  - `16`: `uint8 samplePeak` (`>= 1` indicates beat/peak), `17`: `uint8 frameCounter` (`0..255`)
  - `18..33`: `uint8 fftResult[16]` (16 GEQ bins, `0..255`, `43–86 Hz` through `7.11–9.26 kHz`)
  - `34..35`: `uint16 zeroCrossingCount`
  - `36..39`: `float32 FFT_Magnitude`, `40..43`: `float32 FFT_MajorPeak` (Hz)
- **Safety Invariants**:
  - Sanitize `NaN`/`Inf` IEEE-754 floats to `0.0` before JSON serialization so corrupted UDP datagrams never break browser `JSON.parse()`.
  - Keep WebSocket subscriber queues at `MAX_SUBSCRIBER_QUEUE = 1` (latest-frame-only, drop-oldest) and enable `TCP_NODELAY` on the Hypercorn listening socket so visuals stay tightly synced with live audio without Nagle or queue lag.
  - Keep `Content-Security-Policy` free of `'unsafe-inline'`; allow `'self'` + `https://cdn.jsdelivr.net` for `script-src` and `'self' ws: wss:` for `connect-src`.

## 4. Coding & Testing Standards

Follow **Home Assistant (`homeassistant/core`)** and **NumPy** style across all Python files:

1. **Concise Imperative Docstrings (PEP 257)**: Single-line imperative docstrings on modules, classes, and functions/methods (no verbose `Args:` / `Returns:` boilerplate). Reserve inline comments for *why* non-obvious behavior exists.
2. **Flat Control Flow & Guard Clauses**: Prefer early returns and `continue` over nested conditionals; use `contextlib.suppress(...)` instead of empty `try/except/pass`.
3. **Modern Built-in Type Annotations**: Always include `from __future__ import annotations`; use built-in generics (`tuple[...]`, `list[...]`, `dict[...]`, `set[...]`, `collections.abc.*`) and `X | None` union syntax.
4. **Named Module Constants**: Hoist ports, timeouts, struct definitions, and buffer sizes to `UPPER_CASE` module constants.
5. **Focused, Deduplicated Tests**: Centralize socket/client fixtures in `setUp()` / `asyncSetUp()` with `addCleanup` so individual test methods remain concise and single-purpose.

## 5. Verification Commands & UI Screenshots

Run after every change:

```bash
uv run python -m unittest discover -s tests -v
uv run wled-audio-visualizer --help
```

- **UI Screenshot Policy**: After every visible UI change (layout, controls, charts, or styling), capture a fresh full-dashboard screenshot against a live UDP stream and update `docs/screenshot.png` so `README.md` stays in sync with the current UI.
