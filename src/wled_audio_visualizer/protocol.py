"""Decode and encode WLED AudioReactive V2 UDP Sound Sync packets."""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct
import time
from typing import Any, Literal

DEFAULT_MULTICAST_GROUP = "239.0.0.1"
DEFAULT_UDP_PORT = 11988
FFT_BIN_COUNT = 16
MAX_BIN_VALUE = 255
A4_REFERENCE_HZ = 440.0
A4_MIDI_NUMBER = 69
MIN_PITCH_HZ = 20.0
MAX_PITCH_HZ = 20_000.0
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

V2_HEADER = b"00002\x00"
V2_HEADER_PREFIX = b"00002"
V2_STRUCT_44 = struct.Struct("<6s2BffBB16BHff")
V2_STRUCT_40 = struct.Struct("<6sffBB16Bff")

type ProtocolVersion = Literal["v2", "v2-40"]


@dataclass(frozen=True, slots=True)
class FftBinSpec:
    """Describe one of WLED AudioReactive's 16 Graphic Equalizer FFT frequency bands."""

    index: int
    min_hz: int
    max_hz: int
    label: str
    band_group: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize static FFT bin metadata for the web frontend."""
        return {
            "index": self.index,
            "min_hz": self.min_hz,
            "max_hz": self.max_hz,
            "label": self.label,
            "band_group": self.band_group,
        }


# Exact 512-sample @ 22,050 Hz (43.066 Hz/bin) `fftAddAvg` band table from WLED audioreactive.
FFT_BIN_SPECS: tuple[FftBinSpec, ...] = (
    FftBinSpec(0, 43, 86, "43–86 Hz", "Sub-Bass"),
    FftBinSpec(1, 86, 129, "86–129 Hz", "Sub-Bass"),
    FftBinSpec(2, 129, 216, "129–216 Hz", "Bass"),
    FftBinSpec(3, 216, 301, "216–301 Hz", "Bass"),
    FftBinSpec(4, 301, 430, "301–430 Hz", "Low-Mid"),
    FftBinSpec(5, 430, 560, "430–560 Hz", "Low-Mid"),
    FftBinSpec(6, 560, 818, "560–818 Hz", "Mid"),
    FftBinSpec(7, 818, 1120, "818–1.12k", "Mid"),
    FftBinSpec(8, 1120, 1421, "1.12–1.42k", "Upper-Mid"),
    FftBinSpec(9, 1421, 1895, "1.42–1.90k", "Upper-Mid"),
    FftBinSpec(10, 1895, 2412, "1.90–2.41k", "Upper-Mid"),
    FftBinSpec(11, 2412, 3015, "2.41–3.02k", "Presence"),
    FftBinSpec(12, 3015, 3704, "3.02–3.70k", "Presence"),
    FftBinSpec(13, 3704, 4479, "3.70–4.48k", "Presence"),
    FftBinSpec(14, 4479, 7106, "4.48–7.11k", "Brilliance"),
    FftBinSpec(15, 7106, 9259, "7.11–9.26k", "Brilliance"),
)


class PacketDecodeError(ValueError):
    """Signal that a UDP datagram is not a valid WLED AudioReactive V2 sync packet."""


@dataclass(frozen=True, slots=True)
class AudioSyncFrame:
    """Represent a decoded WLED AudioReactive V2 UDP Sound Sync telemetry frame."""

    protocol_version: ProtocolVersion
    packet_size: int
    sender_ip: str
    sender_port: int
    received_at: float
    sample_raw: float
    sample_smooth: float
    sample_peak: int
    frame_counter: int
    fft_bins: tuple[int, ...]
    zero_crossings: int
    fft_magnitude: float
    fft_major_peak_hz: float
    pressure: float
    musical_note: str
    dominant_bin: int
    raw_hex: str

    def to_dict(self) -> dict[str, Any]:
        """Convert frame into a JSON-safe dictionary for live SSE streaming."""
        return {
            "protocol_version": self.protocol_version,
            "packet_size": self.packet_size,
            "sender_ip": self.sender_ip,
            "sender_port": self.sender_port,
            "received_at": round(self.received_at, 4),
            "sample_raw": round(self.sample_raw, 3),
            "sample_smooth": round(self.sample_smooth, 3),
            "sample_peak": self.sample_peak,
            "frame_counter": self.frame_counter,
            "fft_bins": list(self.fft_bins),
            "zero_crossings": self.zero_crossings,
            "fft_magnitude": round(self.fft_magnitude, 2),
            "fft_major_peak_hz": round(self.fft_major_peak_hz, 2),
            "pressure": round(self.pressure, 3),
            "musical_note": self.musical_note,
            "dominant_bin": self.dominant_bin,
            "raw_hex": self.raw_hex,
        }


def decode_audio_sync_packet(
    payload: bytes,
    sender: tuple[str, int] = ("0.0.0.0", 0),
    received_at: float | None = None,
) -> AudioSyncFrame:
    """Unpack a WLED V2 (44-byte standard or 40-byte draft) UDP Sound Sync datagram."""
    if len(payload) < V2_STRUCT_40.size or payload[:5] != V2_HEADER_PREFIX:
        raise PacketDecodeError(f"Invalid WLED V2 audio sync packet ({len(payload)} bytes)")

    ts = time.time() if received_at is None else received_at
    if len(payload) >= V2_STRUCT_44.size:
        unpacked = V2_STRUCT_44.unpack(payload[: V2_STRUCT_44.size])
        pressure = unpacked[1] + (unpacked[2] / 256.0)
        sample_raw, sample_smooth = _clean_float(unpacked[3]), _clean_float(unpacked[4])
        sample_peak, frame_counter = int(unpacked[5]), int(unpacked[6])
        fft_bins = tuple(int(v) for v in unpacked[7:23])
        zero_crossings = int(unpacked[23])
        fft_mag, fft_peak_hz = _clean_float(unpacked[24]), _clean_float(unpacked[25])
        version: ProtocolVersion = "v2"
    elif len(payload) == V2_STRUCT_40.size:
        unpacked = V2_STRUCT_40.unpack(payload)
        pressure = 0.0
        sample_raw, sample_smooth = _clean_float(unpacked[1]), _clean_float(unpacked[2])
        sample_peak, frame_counter = int(unpacked[3]), int(unpacked[4])
        fft_bins = tuple(int(v) for v in unpacked[5:21])
        zero_crossings = 0
        fft_mag, fft_peak_hz = _clean_float(unpacked[21]), _clean_float(unpacked[22])
        version = "v2-40"
    else:
        raise PacketDecodeError(f"Unsupported V2 packet length: {len(payload)} bytes")

    return AudioSyncFrame(
        protocol_version=version,
        packet_size=len(payload),
        sender_ip=sender[0],
        sender_port=sender[1],
        received_at=ts,
        sample_raw=sample_raw,
        sample_smooth=sample_smooth,
        sample_peak=sample_peak,
        frame_counter=frame_counter,
        fft_bins=fft_bins,
        zero_crossings=zero_crossings,
        fft_magnitude=fft_mag,
        fft_major_peak_hz=fft_peak_hz,
        pressure=pressure,
        musical_note=hz_to_note_name(fft_peak_hz),
        dominant_bin=_resolve_dominant_bin(fft_peak_hz, fft_bins),
        raw_hex=payload[: V2_STRUCT_44.size].hex(),
    )


def encode_v2_packet(
    *,
    sample_raw: float,
    sample_smooth: float,
    sample_peak: int,
    fft_bins: tuple[int, ...] | list[int],
    fft_magnitude: float,
    fft_major_peak_hz: float,
    frame_counter: int = 0,
    zero_crossings: int = 0,
    pressure: float = 0.0,
) -> bytes:
    """Pack a standard 44-byte WLED AudioReactive V2 (`00002`) UDP packet."""
    if len(fft_bins) != FFT_BIN_COUNT:
        raise ValueError(f"fft_bins must contain exactly {FFT_BIN_COUNT} values")

    clamped_pressure = max(0.0, min(255.996, pressure))
    press_int = int(clamped_pressure) & 0xFF
    press_frac = int(round((clamped_pressure - press_int) * 256.0)) & 0xFF
    clamped_bins = [max(0, min(MAX_BIN_VALUE, int(val))) for val in fft_bins]

    return V2_STRUCT_44.pack(
        V2_HEADER,
        press_int,
        press_frac,
        float(sample_raw),
        float(sample_smooth),
        int(sample_peak) & 0xFF,
        int(frame_counter) & 0xFF,
        *clamped_bins,
        int(zero_crossings) & 0xFFFF,
        float(fft_magnitude),
        float(fft_major_peak_hz),
    )


def hz_to_note_name(freq_hz: float) -> str:
    """Map a frequency in Hz to its nearest scientific pitch note (e.g. `A4`)."""
    if not math.isfinite(freq_hz) or not MIN_PITCH_HZ <= freq_hz <= MAX_PITCH_HZ:
        return "—"
    midi = round(A4_MIDI_NUMBER + 12.0 * math.log2(freq_hz / A4_REFERENCE_HZ))
    if not 0 <= midi <= 127:
        return "—"
    return f"{NOTE_NAMES[midi % 12]}{(midi // 12) - 1}"


def find_bin_for_hz(freq_hz: float) -> int:
    """Return the 0..15 WLED GEQ bin index covering `freq_hz`, or -1 if out of band."""
    if not math.isfinite(freq_hz) or freq_hz < FFT_BIN_SPECS[0].min_hz:
        return -1
    for spec in FFT_BIN_SPECS:
        if spec.min_hz <= freq_hz <= spec.max_hz:
            return spec.index
    return -1


def _clean_float(value: float) -> float:
    """Replace NaN or Inf IEEE-754 floats from corrupted UDP frames with 0.0."""
    return float(value) if math.isfinite(value) else 0.0


def _resolve_dominant_bin(freq_hz: float, fft_bins: tuple[int, ...]) -> int:
    """Determine dominant GEQ bin from FFT_MajorPeak or highest bin amplitude."""
    by_hz = find_bin_for_hz(freq_hz)
    if by_hz >= 0:
        return by_hz
    peak_val = max(fft_bins, default=0)
    return fft_bins.index(peak_val) if peak_val > 0 else -1
