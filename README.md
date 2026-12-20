# `wled-audio-visualizer`

A standalone real-time debug visualizer for **WLED AudioReactive V2 UDP Sound Sync** (`"00002"`, 44B/40B) built with **Quart**, **Hypercorn**, and **Chart.js 4**.

![WLED AudioReactive Debug Visualizer](docs/screenshot.png)

> **Purpose:** This is primarily an **analysis and debugging tool** for tuning your WLED AudioReactive setup. Use it to see exactly what your device hears so you can dial in **squelch**, **AGC (automatic gain control)**, **gain**, and **microphone** parameters (input level, placement, mic type) with live feedback instead of guesswork. It is not a general-purpose music visualizer.

**Typical tuning workflow**

- **Squelch**: With the room silent, raise squelch until `sampleRaw` / `sampleSmth` and the FFT bins sit at zero, then lower it just until quiet sounds register.
- **Gain / AGC**: Play typical music and watch the bins and `FFT_Magnitude`; avoid bins pinned at `250–255` (clipping) or barely moving (too quiet), and compare `sampleRaw` vs `sampleSmth` to see how AGC is behaving.
- **Microphone**: Check the 16-band spectrum for noise floor, hum, or missing low/high frequency response to judge mic placement and type.

**Official WLED documentation** (what each setting does and how to configure it): [Audio Reactive WLED](https://kno.wled.ge/advanced/audio-reactive/) — see [Squelch](https://kno.wled.ge/advanced/audio-reactive/#squelch), [Gain](https://kno.wled.ge/advanced/audio-reactive/#gain), and [AGC (Automatic Gain Control)](https://kno.wled.ge/advanced/audio-reactive/#agc-automatic-gain-control).

It listens for WLED AudioReactive multicast/unicast UDP telemetry on port `11988` and streams decoded **16-band GEQ FFT bins**, **raw & smoothed amplitudes**, **beat peak flags**, **dominant frequency (`Hz` + musical note)**, and **packet-drop counters** to a live browser dashboard over **WebSocket (`/api/ws`)**.

## Features

- **16-Band GEQ FFT Spectrum (`fftResult[0..15]`)**: Real-time Chart.js 4 bar chart labeled with WLED's 16 frequency bands (`43–86 Hz` through `7.11–9.26 kHz`), decaying peak-hold markers, `250..255` clipping highlight, and hover tooltips.
- **Realtime Amplitude & Beat Oscilloscope**: Dual-axis Chart.js 4 line plot showing `sampleRaw`, `sampleSmth`, `samplePeak` beat markers (left axis), and `FFT_Magnitude` (right axis), with clickable trace toggles and Auto / Fixed (`0–255`) scaling.
- **DSP Telemetry & Raw Packet Inspector**: Live readouts for `FFT_MajorPeak` (`Hz` + scientific pitch note, e.g. `440.0 Hz / A4`), `zeroCrossingCount`, Q8.8 `pressure`, incoming packet rate (`Hz`), V2 `frameCounter` packet-drop count, and raw hex bytes.

## Prerequisites

- Python 3.12+
- A WLED device (v0.14.1+ / v0.15 / v16.x) with **AudioReactive → UDP Sound Sync → Send Mode (v2)** enabled on port `11988`

## Installation & Quick Start

### Using `uv` (Recommended)

```bash
git clone git@github.com:nkaminski/wled-audio-visualizer.git
cd wled-audio-visualizer
uv run wled-audio-visualizer --open-browser
```

### Using `pip` / `venv`

```bash
git clone git@github.com:nkaminski/wled-audio-visualizer.git
cd wled-audio-visualizer
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
wled-audio-visualizer --open-browser
```

Then open `http://127.0.0.1:8090` in your browser.

## CLI Options

| Flag | Default | Description |
| --- | --- | --- |
| `--udp-port` | `11988` | UDP port for WLED Sound Sync V2 packets |
| `--multicast-group` | `239.0.0.1` | IPv4 multicast group (`""` disables multicast for unicast/broadcast) |
| `--sender-ip` | *(all)* | Optional filter to display packets from a single WLED IP |
| `--web-host` | `127.0.0.1` | Bind host for the HTTP/SSE dashboard |
| `--web-port` | `8090` | Bind port for the HTTP/SSE dashboard |
| `--open-browser` | `false` | Automatically open the dashboard URL in your default browser |
| `--log-level` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |

## Supported WLED V2 Packet Formats

- **V2 Standard (`44` bytes, `"00002\0"`, WLED 0.14.1+ / 0.15 / 16.x / WLED-MM)**: `header[6]`, `pressure[2]`, `sampleRaw`, `sampleSmth`, `samplePeak`, `frameCounter`, `fftResult[16]`, `zeroCrossingCount`, `FFT_Magnitude`, `FFT_MajorPeak`.
- **V2 Early Draft (`40` bytes, `"00002\0"`)**: `header[6]`, `sampleRaw`, `sampleSmth`, `samplePeak`, `frameCounter`, `fftResult[16]`, `FFT_Magnitude`, `FFT_MajorPeak`.

## Running Tests

```bash
uv run python -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
