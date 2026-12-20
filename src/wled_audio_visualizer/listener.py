"""Listen for WLED UDP Sound Sync multicast packets and fan out live telemetry."""

from __future__ import annotations

import asyncio
from collections import deque
import contextlib
import logging
import socket
import struct
import time
from typing import Any

from wled_audio_visualizer.protocol import (
    DEFAULT_MULTICAST_GROUP,
    DEFAULT_UDP_PORT,
    FFT_BIN_SPECS,
    AudioSyncFrame,
    PacketDecodeError,
    decode_audio_sync_packet,
)

LOGGER = logging.getLogger(__name__)

DEFAULT_BIND_HOST = "0.0.0.0"
DEFAULT_HISTORY_LIMIT = 240
# Keep only the latest frame per WebSocket client so visuals never lag behind live audio.
MAX_SUBSCRIBER_QUEUE = 1
RATE_WINDOW_SECONDS = 2.0
MAX_PLAUSIBLE_COUNTER_GAP = 64
UDP_RCVBUF_BYTES = 262_144


class AudioTelemetryHub:
    """Aggregate decoded WLED audio frames, link stats, and live WebSocket subscribers."""

    def __init__(
        self,
        *,
        sender_filter: str | None = None,
        history_limit: int = DEFAULT_HISTORY_LIMIT,
    ) -> None:
        """Initialize ring buffers, drop counters, and subscriber registry."""
        self._sender_filter = sender_filter.strip() if sender_filter else None
        self._history: deque[AudioSyncFrame] = deque(maxlen=history_limit)
        self._arrival_times: deque[float] = deque()
        self._last_counters: dict[str, int] = {}
        self._known_senders: set[str] = set()
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._packets_received = 0
        self._invalid_packets = 0
        self._dropped_frames = 0

    def ingest_datagram(
        self,
        payload: bytes,
        sender: tuple[str, int],
        received_at: float | None = None,
    ) -> AudioSyncFrame | None:
        """Decode an incoming UDP datagram, update link stats, and notify subscribers."""
        sender_ip = sender[0]
        if self._sender_filter and sender_ip != self._sender_filter:
            return None

        try:
            frame = decode_audio_sync_packet(payload, sender=sender, received_at=received_at)
        except PacketDecodeError:
            self._invalid_packets += 1
            return None

        now = time.monotonic()
        self._packets_received += 1
        self._known_senders.add(sender_ip)
        self._arrival_times.append(now)
        self._track_frame_counter(sender_ip, frame.frame_counter)
        self._history.append(frame)

        event = {"frame": frame.to_dict(), "stats": self._stats_dict(now)}
        self._broadcast(event)
        return frame

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """Register a bounded queue to receive real-time frame events."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=MAX_SUBSCRIBER_QUEUE)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Remove a subscriber queue on client disconnect."""
        self._subscribers.discard(queue)

    def reset_stats(self) -> None:
        """Clear accumulated packet counters, drops, and frame history."""
        self._history.clear()
        self._arrival_times.clear()
        self._last_counters.clear()
        self._packets_received = 0
        self._invalid_packets = 0
        self._dropped_frames = 0

    def snapshot(self) -> dict[str, Any]:
        """Return static bin metadata, link stats, and buffered waveform history."""
        now = time.monotonic()
        return {
            "bins": [spec.to_dict() for spec in FFT_BIN_SPECS],
            "stats": self._stats_dict(now),
            "history": [frame.to_dict() for frame in self._history],
        }

    def _packets_per_second(self, now: float) -> float:
        """Calculate rolling incoming packet rate in Hz."""
        cutoff = now - RATE_WINDOW_SECONDS
        while self._arrival_times and self._arrival_times[0] < cutoff:
            self._arrival_times.popleft()
        count = len(self._arrival_times)
        if count < 2:
            return (1.0 / RATE_WINDOW_SECONDS) if count == 1 else 0.0
        return (count - 1) / max(0.05, now - self._arrival_times[0])

    def _track_frame_counter(self, sender_ip: str, counter: int | None) -> None:
        """Detect dropped V2 UDP packets via rolling 8-bit `frameCounter` gaps."""
        if counter is None:
            return
        prev = self._last_counters.get(sender_ip)
        self._last_counters[sender_ip] = counter
        if prev is None:
            return
        gap = (counter - ((prev + 1) & 0xFF)) & 0xFF
        if 1 <= gap <= MAX_PLAUSIBLE_COUNTER_GAP:
            self._dropped_frames += gap

    def _stats_dict(self, now: float) -> dict[str, Any]:
        """Build telemetry summary dictionary included with snapshots and events."""
        return {
            "packets_received": self._packets_received,
            "invalid_packets": self._invalid_packets,
            "dropped_frames": self._dropped_frames,
            "packets_per_second": round(self._packets_per_second(now), 1),
            "known_senders": sorted(self._known_senders),
            "sender_filter": self._sender_filter,
        }

    def _broadcast(self, event: dict[str, Any]) -> None:
        """Push event to all subscriber queues without blocking on slow clients."""
        for queue in tuple(self._subscribers):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(event)


class _UdpDatagramProtocol(asyncio.DatagramProtocol):
    """Forward incoming asyncio UDP datagrams into `AudioTelemetryHub`."""

    def __init__(self, hub: AudioTelemetryHub) -> None:
        """Bind UDP protocol callbacks to the telemetry hub."""
        self._hub = hub

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        """Ingest a raw UDP packet arriving from the network."""
        self._hub.ingest_datagram(data, sender=(str(addr[0]), int(addr[1])))

    def error_received(self, exc: Exception) -> None:
        """Log transient socket receive errors without terminating the listener."""
        LOGGER.warning("UDP socket error: %s", exc)


def create_udp_sync_socket(
    *,
    bind_host: str = DEFAULT_BIND_HOST,
    port: int = DEFAULT_UDP_PORT,
    multicast_group: str = DEFAULT_MULTICAST_GROUP,
) -> socket.socket:
    """Create a bound non-blocking UDP socket joined to the WLED multicast group."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            with contextlib.suppress(OSError):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        with contextlib.suppress(OSError):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, UDP_RCVBUF_BYTES)

        sock.bind((bind_host, port))
        sock.setblocking(False)
        if multicast_group:
            mreq = struct.pack("=4s4s", socket.inet_aton(multicast_group), socket.inet_aton("0.0.0.0"))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
    except Exception:
        sock.close()
        raise
    return sock


async def start_udp_listener(
    hub: AudioTelemetryHub,
    *,
    bind_host: str = DEFAULT_BIND_HOST,
    port: int = DEFAULT_UDP_PORT,
    multicast_group: str = DEFAULT_MULTICAST_GROUP,
) -> asyncio.DatagramTransport:
    """Start the asyncio UDP datagram endpoint feeding `hub`."""
    sock = create_udp_sync_socket(bind_host=bind_host, port=port, multicast_group=multicast_group)
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: _UdpDatagramProtocol(hub),
        sock=sock,
    )
    return transport
