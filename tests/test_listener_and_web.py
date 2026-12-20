"""Test live UDP reception, drop tracking, Quart HTTP routes, and WebSocket streaming."""

from __future__ import annotations

import asyncio
import json
import socket
import unittest

from wled_audio_visualizer.listener import AudioTelemetryHub, start_udp_listener
from wled_audio_visualizer.protocol import encode_v2_packet
from wled_audio_visualizer.web_ui import create_app


class TestListenerAndWebVisualizer(unittest.IsolatedAsyncioTestCase):
    """Verify end-to-end UDP ingestion, telemetry stats, HTTP routes, and WebSocket stream."""

    async def asyncSetUp(self) -> None:
        """Start an isolated loopback UDP listener and Quart test client."""
        self.hub = AudioTelemetryHub()
        self.transport = await start_udp_listener(
            self.hub,
            bind_host="127.0.0.1",
            port=0,
            multicast_group="",
        )
        self.addCleanup(self.transport.close)
        self.udp_port = int(self.transport.get_extra_info("sockname")[1])
        self.client = create_app(self.hub).test_client()

    def _send_udp(self, counter: int, peak: int = 0, bin0: int = 120) -> None:
        """Send a valid 44-byte WLED V2 packet to the loopback UDP listener."""
        pkt = encode_v2_packet(
            sample_raw=150.0,
            sample_smooth=110.0,
            sample_peak=peak,
            fft_bins=[bin0] + [20] * 15,
            fft_magnitude=1800.0,
            fft_major_peak_hz=64.0,
            frame_counter=counter,
        )
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.sendto(pkt, ("127.0.0.1", self.udp_port))

    async def test_udp_ingestion_and_frame_counter_drop_tracking(self) -> None:
        """Receive live UDP packets and detect exact `frameCounter` drops with wraparound."""
        for seq in (254, 255, 0, 4):
            self._send_udp(counter=seq, peak=1 if seq == 4 else 0, bin0=200)
        await asyncio.sleep(0.08)

        snap = self.hub.snapshot()
        self.assertEqual((snap["stats"]["packets_received"], snap["stats"]["dropped_frames"]), (4, 3))
        self.assertEqual(snap["history"][-1]["fft_bins"][0], 200)

    async def test_dashboard_assets_and_snapshot_endpoint(self) -> None:
        """Serve strict-CSP static assets and return buffered telemetry on `/api/snapshot`."""
        idx = await self.client.get("/")
        css = await self.client.get("/app.css")
        js = await self.client.get("/app.js")
        self.assertEqual((idx.status_code, css.status_code, js.status_code), (200, 200, 200))
        self.assertIn("https://cdn.jsdelivr.net", idx.headers["Content-Security-Policy"])
        self.assertEqual(js.headers["Cache-Control"], "no-store")

        self._send_udp(counter=1, bin0=180)
        await asyncio.sleep(0.05)
        snap = await self.client.get("/api/snapshot")
        self.assertEqual(snap.status_code, 200)
        self.assertEqual((await snap.get_json())["stats"]["packets_received"], 1)

    async def test_live_websocket_delivers_udp_frame(self) -> None:
        """Push a live UDP WLED packet through `/api/ws` WebSocket in real time."""
        async with self.client.websocket("/api/ws") as ws:
            await asyncio.sleep(0.02)
            self._send_udp(counter=10, peak=1, bin0=244)
            raw = await asyncio.wait_for(ws.receive(), timeout=2.0)
            event = json.loads(raw)
            self.assertEqual((event["frame"]["fft_bins"][0], event["frame"]["sample_peak"]), (244, 1))
