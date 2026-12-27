"""Unit tests for AudioWaveformWidget streaming playback, WSOLA pitch-preserving time-stretch & seek."""

from __future__ import annotations

import sys
import types
import unittest
from unittest import mock

import numpy as np
from imgui_bundle import ImVec2, imgui

from imgui_kit import AudioWaveformWidget, DARK_THEME, wsola_time_stretch


def _dominant_freq_hz(signal: np.ndarray, sr: int) -> float:
    """Estimate dominant frequency of a 1D signal via Hann-windowed FFT."""
    if len(signal) < 64:
        return 0.0
    # Trim edges slightly so startup/tail fades don't bias FFT
    margin = min(len(signal) // 10, 400)
    core = signal[margin : len(signal) - margin] if len(signal) > 2 * margin + 64 else signal
    win = np.hanning(len(core))
    spec = np.abs(np.fft.rfft(core * win))
    freqs = np.fft.rfftfreq(len(core), d=1.0 / sr)
    peak_idx = int(np.argmax(spec[1:])) + 1
    return float(freqs[peak_idx])


class _FakeCallbackStop(Exception):
    pass


class _FakeOutputStream:
    """In-memory mock of sounddevice.OutputStream for deterministic headless tests."""

    instances: list[_FakeOutputStream] = []

    def __init__(self, *, samplerate: int, channels: int, dtype: str, blocksize: int, callback) -> None:
        self.samplerate = samplerate
        self.channels = channels
        self.dtype = dtype
        self.blocksize = blocksize
        self.callback = callback
        self.started = False
        self.stopped = False
        self.closed = False
        _FakeOutputStream.instances.append(self)

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True

    def close(self) -> None:
        self.closed = True

    def pump(self, blocks: int = 1) -> tuple[list[np.ndarray], bool]:
        out: list[np.ndarray] = []
        stopped_by_cb = False
        for _ in range(blocks):
            buf = np.zeros((self.blocksize, self.channels), dtype=np.float32)
            try:
                self.callback(buf, self.blocksize, None, None)
            except _FakeCallbackStop:
                out.append(buf[:, 0].copy())
                stopped_by_cb = True
                break
            out.append(buf[:, 0].copy())
        return out, stopped_by_cb


def _fake_sd_module() -> types.ModuleType:
    mod = types.ModuleType("sounddevice")
    mod.OutputStream = _FakeOutputStream  # type: ignore[attr-defined]
    mod.CallbackStop = _FakeCallbackStop  # type: ignore[attr-defined]
    return mod


class AudioWaveformTests(unittest.TestCase):
    def test_wsola_length_ratios_and_pitch_preservation(self) -> None:
        sr = 16000
        t = np.arange(sr, dtype=np.float32) / sr  # 1.0s
        sine_440 = (0.7 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)

        # 1.0x pass-through
        out_1x = wsola_time_stretch(sine_440, sr, 1.0)
        self.assertEqual(len(out_1x), len(sine_440))
        np.testing.assert_allclose(out_1x, sine_440, atol=1e-6)

        # 0.5x -> ~2x length, pitch still 440 Hz
        out_05 = wsola_time_stretch(sine_440, sr, 0.5)
        self.assertAlmostEqual(len(out_05) / len(sine_440), 2.0, delta=0.05)
        self.assertAlmostEqual(_dominant_freq_hz(out_05, sr), 440.0, delta=8.0)

        # 1.5x -> ~0.67x length, pitch still 440 Hz
        out_15 = wsola_time_stretch(sine_440, sr, 1.5)
        self.assertAlmostEqual(len(out_15) / len(sine_440), 1.0 / 1.5, delta=0.05)
        self.assertAlmostEqual(_dominant_freq_hz(out_15, sr), 440.0, delta=8.0)

        # 2.0x -> ~0.5x length, pitch still 440 Hz
        out_20 = wsola_time_stretch(sine_440, sr, 2.0)
        self.assertAlmostEqual(len(out_20) / len(sine_440), 0.5, delta=0.05)
        self.assertAlmostEqual(_dominant_freq_hz(out_20, sr), 440.0, delta=8.0)

    def test_streaming_play_pause_resume_seek_speed_and_end_reset(self) -> None:
        _FakeOutputStream.instances.clear()
        sr = 16000
        t = np.arange(sr * 4, dtype=np.float32) / sr  # 4.0s
        sig = (0.5 * np.sin(2.0 * np.pi * 330.0 * t)).astype(np.float32)

        w = AudioWaveformWidget("##test_wave", sample_rate=sr, enable_shortcuts=True)
        w.set_audio(sig, sr)
        self.assertAlmostEqual(w.duration_s, 4.0, places=3)
        self.assertFalse(w.is_playing)
        self.assertFalse(w.is_paused)
        self.assertEqual(w.playback_speed, 1.0)

        # Speed clamping to [0.5, 2.0]
        w.set_playback_speed(0.1)
        self.assertEqual(w.playback_speed, 0.5)
        w.set_playback_speed(5.0)
        self.assertEqual(w.playback_speed, 2.0)
        w.set_playback_speed(1.0)
        self.assertEqual(w.playback_speed, 1.0)

        # Seek while stopped & clamping
        w.seek(1.5)
        self.assertAlmostEqual(w.playback_position_s, 1.5, delta=0.01)
        w.seek_relative(-10.0)
        self.assertAlmostEqual(w.playback_position_s, 0.0, delta=0.01)
        w.seek_relative(2.0)
        self.assertAlmostEqual(w.playback_position_s, 2.0, delta=0.01)
        w.seek(999.0)
        self.assertLessEqual(w.playback_position_s, 4.0)
        w.seek(0.0)

        with mock.patch.dict(sys.modules, {"sounddevice": _fake_sd_module()}):
            # Play from 0.0 -> pump 10 blocks (5120 samples = 0.32s)
            w.play()
            self.assertTrue(w.is_playing)
            self.assertFalse(w.is_paused)
            st1 = _FakeOutputStream.instances[-1]
            self.assertTrue(st1.started)
            _, done = st1.pump(10)
            self.assertFalse(done)
            pos_after_10 = w.playback_position_s
            self.assertAlmostEqual(pos_after_10, 5120 / sr, delta=0.02)

            # Switch speed live to 1.5x -> original-audio position stays continuous!
            w.set_playback_speed(1.5)
            self.assertAlmostEqual(w.playback_position_s, pos_after_10, delta=0.02)
            _, done = st1.pump(5)
            self.assertFalse(done)
            self.assertGreater(w.playback_position_s, pos_after_10)

            # Pause preserves position & closes OutputStream
            w.pause()
            self.assertFalse(w.is_playing)
            self.assertTrue(w.is_paused)
            self.assertTrue(st1.closed)
            paused_pos = w.playback_position_s

            # toggle_play_pause resumes from paused_pos
            w.toggle_play_pause()
            self.assertTrue(w.is_playing)
            self.assertFalse(w.is_paused)
            self.assertAlmostEqual(w.playback_position_s, paused_pos, delta=0.02)

            # Pump until end -> auto-stops and resets playhead to 0.0
            st2 = _FakeOutputStream.instances[-1]
            _, done = st2.pump(400)
            self.assertTrue(done)
            self.assertFalse(w.is_playing)
            self.assertFalse(w.is_paused)
            self.assertAlmostEqual(w.playback_position_s, 0.0, delta=0.01)

            # Stop / clear / dispose cleanly closes stream
            w.play()
            st3 = _FakeOutputStream.instances[-1]
            w.clear()
            self.assertTrue(st3.closed)
            self.assertFalse(w.is_playing)

    def test_audio_waveform_headless_render_smoke(self) -> None:
        sr = 16000
        sig = np.sin(2.0 * np.pi * 440.0 * np.arange(sr, dtype=np.float32) / sr).astype(np.float32)
        w = AudioWaveformWidget("##wave_smoke", label="Test Audio", sample_rate=sr, enable_shortcuts=True)
        w.set_audio(sig, sr)
        w.seek(0.4)
        w.set_playback_speed(1.2)

        ctx = imgui.create_context()
        try:
            io = imgui.get_io()
            io.set_ini_filename("")
            io.display_size = ImVec2(900, 500)
            io.delta_time = 1.0 / 60.0
            io.backend_flags |= imgui.BackendFlags_.renderer_has_textures

            imgui.new_frame()
            imgui.begin("WaveHost")
            w.render(theme=DARK_THEME, lang="zh")
            imgui.end()
            imgui.render()
        finally:
            w.dispose()
            imgui.destroy_context(ctx)


if __name__ == "__main__":
    unittest.main()
