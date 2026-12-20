"""Create the Quart web dashboard and low-latency WebSocket streaming app."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from quart import Quart, Response, jsonify, websocket

from wled_audio_visualizer.listener import AudioTelemetryHub

DEFAULT_WEB_HOST = "127.0.0.1"
DEFAULT_WEB_PORT = 8090
STATIC_DIR = Path(__file__).resolve().parent / "static"
CSP_HEADER = (
    "default-src 'none'; "
    "script-src 'self' https://cdn.jsdelivr.net; "
    "style-src 'self'; "
    "connect-src 'self' ws: wss:; "
    "img-src 'self' data:; "
    "frame-ancestors 'none'; "
    "base-uri 'none'"
)


def create_app(hub: AudioTelemetryHub) -> Quart:
    """Build the Quart application serving static Chart.js assets and WebSocket frames."""
    app = Quart(__name__, static_folder=str(STATIC_DIR), static_url_path="")

    @app.after_request
    async def _set_security_headers(response: Response) -> Response:
        """Attach strict CSP, MIME, and no-store headers to every HTTP response."""
        response.headers["Content-Security-Policy"] = CSP_HEADER
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    async def index() -> Response:
        """Serve the Chart.js dashboard HTML page."""
        return await app.send_static_file("index.html")

    @app.get("/api/snapshot")
    async def snapshot() -> Response:
        """Return static FFT bin metadata, link metrics, and buffered frame history."""
        return jsonify(hub.snapshot())

    @app.post("/api/reset")
    async def reset() -> Response:
        """Clear accumulated packet counters, drop counts, and frame history."""
        hub.reset_stats()
        return jsonify({"ok": True})

    @app.websocket("/api/ws")
    async def stream_ws() -> None:
        """Push live decoded WLED V2 frames immediately over WebSocket."""
        await websocket.accept()
        queue = hub.subscribe()
        try:
            while True:
                event = await queue.get()
                await websocket.send(json.dumps(event, separators=(",", ":")))
        except asyncio.CancelledError:
            return
        finally:
            hub.unsubscribe(queue)

    return app
