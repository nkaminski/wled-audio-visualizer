"""Run the standalone WLED AudioReactive UDP visualizer via Hypercorn."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
import contextlib
import logging
import socket
import webbrowser

from hypercorn.asyncio import serve
from hypercorn.config import Config as HypercornConfig

from wled_audio_visualizer.listener import (
    DEFAULT_BIND_HOST,
    AudioTelemetryHub,
    start_udp_listener,
)
from wled_audio_visualizer.protocol import DEFAULT_MULTICAST_GROUP, DEFAULT_UDP_PORT
from wled_audio_visualizer.web_ui import (
    DEFAULT_WEB_HOST,
    DEFAULT_WEB_PORT,
    create_app,
)

LOGGER = logging.getLogger(__name__)
LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for `wled-audio-visualizer`."""
    parser = argparse.ArgumentParser(
        prog="wled-audio-visualizer",
        description="Real-time WLED AudioReactive V2 UDP Sound Sync FFT and amplitude debug tool.",
    )
    parser.add_argument("--udp-port", type=int, default=DEFAULT_UDP_PORT, help=f"UDP port (default: {DEFAULT_UDP_PORT}).")
    parser.add_argument(
        "--multicast-group",
        type=str,
        default=DEFAULT_MULTICAST_GROUP,
        help=f"IPv4 multicast group, or '' for unicast/broadcast (default: {DEFAULT_MULTICAST_GROUP}).",
    )
    parser.add_argument("--sender-ip", type=str, default=None, help="Optional WLED sender IP filter.")
    parser.add_argument("--web-host", type=str, default=DEFAULT_WEB_HOST, help=f"Web bind host (default: {DEFAULT_WEB_HOST}).")
    parser.add_argument("--web-port", type=int, default=DEFAULT_WEB_PORT, help=f"Web bind port (default: {DEFAULT_WEB_PORT}).")
    parser.add_argument("--open-browser", action="store_true", help="Open dashboard URL in the default browser.")
    parser.add_argument("--log-level", default="INFO", choices=("DEBUG", "INFO", "WARNING", "ERROR"))
    return parser


async def _run_service(args: argparse.Namespace) -> None:
    """Start the UDP listener and serve the Quart visualizer app via Hypercorn."""
    hub = AudioTelemetryHub(sender_filter=args.sender_ip)
    transport = await start_udp_listener(
        hub,
        bind_host=DEFAULT_BIND_HOST,
        port=args.udp_port,
        multicast_group=args.multicast_group.strip(),
    )
    app = create_app(hub)
    # Set TCP_NODELAY on the listening socket so accepted WebSocket connections inherit it,
    # avoiding 40-200ms Nagle/Delayed-ACK jitter on small 50 Hz audio frames.
    listen_sock = _create_nodelay_listen_socket(args.web_host, args.web_port)
    hcfg = HypercornConfig()
    hcfg.bind = [f"fd://{listen_sock.fileno()}"]
    hcfg.accesslog = None

    try:
        url = f"http://{args.web_host}:{args.web_port}"
        LOGGER.info(
            "Listening for WLED UDP Sound Sync V2 on %s:%d (multicast=%s)",
            DEFAULT_BIND_HOST,
            args.udp_port,
            args.multicast_group or "disabled",
        )
        LOGGER.info("Open visualizer dashboard at %s", url)
        if args.open_browser:
            webbrowser.open(url)
        await serve(app, hcfg)
    finally:
        with contextlib.suppress(OSError):
            listen_sock.close()
        transport.close()


def _create_nodelay_listen_socket(host: str, port: int) -> socket.socket:
    """Create a non-blocking TCP listening socket with TCP_NODELAY enabled."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock.bind((host, port))
    sock.listen(128)
    sock.setblocking(False)
    return sock


def main(argv: Sequence[str] | None = None) -> None:
    """Parse CLI options, configure logging, and run the visualizer event loop."""
    args = build_arg_parser().parse_args(argv)
    logging.basicConfig(level=getattr(logging, args.log_level), format=LOG_FORMAT)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_run_service(args))


if __name__ == "__main__":
    main()
