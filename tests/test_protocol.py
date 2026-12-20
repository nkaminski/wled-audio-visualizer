"""Test WLED AudioReactive V2 binary packet decoding, encoding, and pitch helpers."""

from __future__ import annotations

import json
import math
import unittest

from wled_audio_visualizer.protocol import (
    V2_STRUCT_40,
    V2_STRUCT_44,
    PacketDecodeError,
    decode_audio_sync_packet,
    encode_v2_packet,
    find_bin_for_hz,
    hz_to_note_name,
)


class TestAudioSyncProtocol(unittest.TestCase):
    """Verify decoding across WLED V2 UDP Sound Sync packet layouts."""

    def setUp(self) -> None:
        """Prepare canonical 16-bin FFT spectrum fixture."""
        self.bins = tuple(range(10, 170, 10))

    def test_v2_44_byte_round_trip(self) -> None:
        """Encode and decode a canonical 44-byte WLED V2 packet accurately."""
        raw = encode_v2_packet(
            sample_raw=182.5,
            sample_smooth=140.25,
            sample_peak=1,
            fft_bins=self.bins,
            fft_magnitude=2048.5,
            fft_major_peak_hz=440.0,
            frame_counter=77,
            zero_crossings=42,
            pressure=68.5,
        )
        self.assertEqual(len(raw), V2_STRUCT_44.size)
        frame = decode_audio_sync_packet(raw, sender=("192.168.1.22", 11988), received_at=100.0)
        self.assertEqual(frame.protocol_version, "v2")
        self.assertAlmostEqual(frame.sample_raw, 182.5, places=2)
        self.assertAlmostEqual(frame.sample_smooth, 140.25, places=2)
        self.assertEqual((frame.sample_peak, frame.frame_counter, frame.zero_crossings), (1, 77, 42))
        self.assertEqual(frame.fft_bins, self.bins)
        self.assertAlmostEqual(frame.pressure, 68.5, places=2)
        self.assertEqual((frame.musical_note, frame.dominant_bin), ("A4", 5))

    def test_v2_40_byte_early_draft_decoding(self) -> None:
        """Decode early 40-byte V2 packets without pressure or zeroCrossingCount."""
        raw = V2_STRUCT_40.pack(b"00002\x00", 95.0, 80.0, 2, 12, *self.bins, 900.0, 110.0)
        frame = decode_audio_sync_packet(raw)
        self.assertEqual((frame.protocol_version, frame.musical_note, frame.dominant_bin), ("v2-40", "A2", 1))
        self.assertEqual(frame.fft_bins, self.bins)

    def test_non_finite_floats_sanitized_for_json(self) -> None:
        """Replace NaN/Inf floats with 0.0 so SSE JSON encoding never fails."""
        raw = encode_v2_packet(
            sample_raw=math.nan,
            sample_smooth=math.inf,
            sample_peak=0,
            fft_bins=self.bins,
            fft_magnitude=-math.inf,
            fft_major_peak_hz=math.nan,
        )
        frame = decode_audio_sync_packet(raw)
        serialized = json.dumps(frame.to_dict(), allow_nan=False)
        self.assertIn('"sample_raw": 0.0', serialized)
        self.assertEqual(frame.musical_note, "—")

    def test_invalid_packets_raise_decode_error(self) -> None:
        """Reject short datagrams and non-V2 protocol headers."""
        for bad in (b"short", b"00001\x00" + b"\x00" * 82, b"99999\x00" + b"\x00" * 40):
            with self.assertRaises(PacketDecodeError):
                decode_audio_sync_packet(bad)

    def test_pitch_and_bin_helpers(self) -> None:
        """Map frequencies to musical notes and WLED GEQ bin indices."""
        self.assertEqual((hz_to_note_name(440.0), hz_to_note_name(5.0)), ("A4", "—"))
        self.assertEqual((find_bin_for_hz(60.0), find_bin_for_hz(8000.0), find_bin_for_hz(10.0)), (0, 15, -1))
