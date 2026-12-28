"""Interactive zoomable AudioWaveformWidget with streaming playback, WSOLA time-stretch, seek, shortcuts & export."""

from __future__ import annotations

import os
import subprocess
import threading
import time
import wave
from typing import Any

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette, accent_button, danger_button, success_button, u32, with_alpha
from .base import TextOrFn, current_dialogs, current_lang, current_theme, resolve_text
from .helpers import tooltip
from .stepped_slider import SteppedSlider

_MIN_SPEED = 0.5
_MAX_SPEED = 2.0

_AUDIO_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "empty": "暂无音频",
        "play": "播放",
        "pause": "暂停",
        "resume": "继续",
        "play_all": "播放全部",
        "play_sel": "播放选区",
        "stop": "停止",
        "seek_back": "后退 {s:g}s",
        "seek_fwd": "前进 {s:g}s",
        "speed_tip": "变速不变调 (0.5x ~ 2.0x)\n左键/右键点击重置为 1.0x",
        "rec_start": "开始录音",
        "rec_stop": "停止录音",
        "save_wav": "保存 WAV",
        "save_sel_wav": "保存选区 WAV",
        "save_mp3": "保存 MP3",
        "save_sel_mp3": "保存选区 MP3",
        "fit": "全部(1x)",
        "clear_sel": "清除选区",
        "hint": "单击定位 | 左键拖选 | 滚轮缩放 | 右键平移",
        "sel_range": "已选",
        "fine_tune": "精确选区时间微调（键盘步进）",
        "sel_start": "选区起点 (秒)",
        "sel_end": "选区终点 (秒)",
        "dlg_wav": "保存音频为 WAV",
        "dlg_mp3": "保存音频为 MP3",
    },
    "en": {
        "empty": "No audio loaded",
        "play": "Play",
        "pause": "Pause",
        "resume": "Resume",
        "play_all": "Play All",
        "play_sel": "Play Selection",
        "stop": "Stop",
        "seek_back": "Back {s:g}s",
        "seek_fwd": "Forward {s:g}s",
        "speed_tip": "Pitch-preserving speed (0.5x ~ 2.0x)\nClick to reset to 1.0x",
        "rec_start": "Record",
        "rec_stop": "Stop Rec",
        "save_wav": "Save WAV",
        "save_sel_wav": "Save Selection WAV",
        "save_mp3": "Save MP3",
        "save_sel_mp3": "Save Selection MP3",
        "fit": "Fit (1x)",
        "clear_sel": "Clear Selection",
        "hint": "Click: Seek | Left drag: Select | Wheel: Zoom | Right drag: Pan",
        "sel_range": "Selected",
        "fine_tune": "Fine-Tune Selection (Keyboard)",
        "sel_start": "Start (s)",
        "sel_end": "End (s)",
        "dlg_wav": "Save Audio as WAV",
        "dlg_mp3": "Save Audio as MP3",
    },
    "ja": {
        "empty": "音声なし",
        "play": "再生",
        "pause": "一時停止",
        "resume": "再開",
        "play_all": "全体再生",
        "play_sel": "選択範囲再生",
        "stop": "停止",
        "seek_back": "{s:g}秒戻る",
        "seek_fwd": "{s:g}秒進む",
        "speed_tip": "音程維持の再生速度 (0.5x ~ 2.0x)\nクリックで 1.0x にリセット",
        "rec_start": "録音開始",
        "rec_stop": "録音停止",
        "save_wav": "WAV 保存",
        "save_sel_wav": "選択 WAV 保存",
        "save_mp3": "MP3 保存",
        "save_sel_mp3": "選択 MP3 保存",
        "fit": "全体(1x)",
        "clear_sel": "選択解除",
        "hint": "クリック: 移動 | 左ドラッグ: 選択 | ホイール: 拡大 | 右ドラッグ: 移動",
        "sel_range": "選択中",
        "fine_tune": "選択範囲の微調整（キーボード）",
        "sel_start": "開始 (秒)",
        "sel_end": "終了 (秒)",
        "dlg_wav": "WAV として保存",
        "dlg_mp3": "MP3 として保存",
    },
}


def _tr(lang: str, key: str) -> str:
    return _AUDIO_I18N.get(lang, _AUDIO_I18N["en"]).get(key, _AUDIO_I18N["en"][key])


def _clamp_speed(rate: float) -> float:
    val = round(float(rate) * 10.0) / 10.0
    return max(_MIN_SPEED, min(_MAX_SPEED, val))


# ---------------------------------------------------------------------------
# Pure-NumPy Pitch-Preserving WSOLA Time-Stretch Engine
# ---------------------------------------------------------------------------
class _WSOLAEngine:
    """Streaming pure-NumPy Waveform Similarity Overlap-Add (WSOLA) time-stretcher.

    Uses a 25ms periodic Hann window at 50% overlap (exact COLA = 1.0) and
    cross-correlation alignment within +/-10ms to preserve vocal pitch cleanly.
    When ``speed == 1.0``, bypasses overlap-add with zero-copy pass-through.
    """

    def __init__(self, sample_rate: int) -> None:
        import numpy as np

        self.sr = max(8000, int(sample_rate))
        # Even window length (~25ms) so half-hop hs = win_len // 2 is exact
        w = max(256, int(round(self.sr * 0.025)))
        if w % 2 != 0:
            w += 1
        self.win_len: int = w
        self.hs: int = w // 2
        self.delta: int = max(48, int(round(self.sr * 0.010)))
        n = np.arange(self.win_len, dtype=np.float32)
        self.window = (0.5 * (1.0 - np.cos(2.0 * np.pi * n / float(self.win_len)))).astype(np.float32)

        self._tail = np.zeros(self.hs, dtype=np.float32)
        self._out_buf = np.empty(0, dtype=np.float32)
        self._out_off: int = 0
        self._prev_actual: int = -1
        self._fade_in_rem: int = 0
        self._fade_in_total: int = max(32, int(round(self.sr * 0.005)))

    def reset(self, *, fade_in: bool = False) -> None:
        import numpy as np

        self._tail.fill(0.0)
        self._out_buf = np.empty(0, dtype=np.float32)
        self._out_off = 0
        self._prev_actual = -1
        self._fade_in_rem = self._fade_in_total if fade_in else 0

    def _produce_hop(self, src: Any, src_pos: float, start_i: int, end_i: int, speed: float) -> tuple[Any, float, bool]:
        """Generate one synthesis hop (``hs`` samples) and advance ``src_pos``."""
        import numpy as np

        win = self.win_len
        hs = self.hs
        if src_pos >= end_i:
            return np.zeros(hs, dtype=np.float32), float(end_i), True

        target = int(round(src_pos))
        if self._prev_actual < 0:
            actual = max(start_i, min(end_i - win, target)) if (end_i - start_i) >= win else start_i
            if actual + win <= end_i:
                seg = src[actual : actual + win] * self.window
            else:
                seg = np.zeros(win, dtype=np.float32)
                avail = max(0, end_i - actual)
                if avail > 0:
                    seg[:avail] = src[actual : actual + avail]
                seg *= self.window
            out = seg[:hs].copy()
            self._tail = seg[hs:].copy()
            self._prev_actual = actual
            next_pos = src_pos + hs * speed
            return out, next_pos, next_pos >= end_i

        # Natural continuation reference from previous frame
        ref_start = self._prev_actual + hs
        ref_end = min(end_i, ref_start + hs)
        actual = target
        if ref_end - ref_start >= 16 and (end_i - start_i) >= win:
            ref = src[ref_start:ref_end]
            rlen = len(ref)
            s_lo = max(start_i, target - self.delta)
            s_hi = min(end_i - win, target + self.delta)
            if s_hi > s_lo:
                region_end = min(end_i, s_hi + rlen)
                region = src[s_lo:region_end]
                if len(region) >= rlen:
                    corr = np.correlate(region, ref, mode="valid")
                    if len(corr) > 0:
                        best_off = int(np.argmax(corr))
                        actual = s_lo + best_off
            else:
                actual = max(start_i, min(end_i - win, target))
        else:
            actual = max(start_i, min(max(start_i, end_i - 1), target))

        if actual + win <= end_i:
            seg = src[actual : actual + win] * self.window
        else:
            seg = np.zeros(win, dtype=np.float32)
            avail = max(0, end_i - actual)
            if avail > 0:
                seg[:avail] = src[actual : actual + avail]
            seg *= self.window

        out = self._tail + seg[:hs]
        self._tail = seg[hs:].copy()
        self._prev_actual = actual
        next_pos = src_pos + hs * speed
        return out, next_pos, next_pos >= end_i

    def render_block(
        self,
        src: Any,
        src_pos: float,
        start_i: int,
        end_i: int,
        n_frames: int,
        speed: float,
    ) -> tuple[Any, float, bool]:
        """Render ``n_frames`` float32 samples at ``speed``; returns ``(block, new_src_pos, finished)``."""
        import numpy as np

        if src_pos >= end_i or start_i >= end_i:
            return np.zeros(n_frames, dtype=np.float32), float(end_i), True

        # Zero-copy fast path at 1.0x
        if abs(speed - 1.0) < 1e-3:
            self._out_buf = np.empty(0, dtype=np.float32)
            self._out_off = 0
            self._prev_actual = -1
            idx = max(start_i, int(round(src_pos)))
            avail = max(0, end_i - idx)
            take = min(n_frames, avail)
            out = np.zeros(n_frames, dtype=np.float32)
            if take > 0:
                out[:take] = src[idx : idx + take]
            if self._fade_in_rem > 0 and take > 0:
                fl = min(take, self._fade_in_rem)
                done = self._fade_in_total - self._fade_in_rem
                ramp = np.linspace(done / self._fade_in_total, (done + fl) / self._fade_in_total, fl, dtype=np.float32)
                out[:fl] *= ramp
                self._fade_in_rem -= fl
            new_pos = float(idx + take)
            return out, new_pos, (idx + take) >= end_i

        out = np.zeros(n_frames, dtype=np.float32)
        written = 0
        pos = float(src_pos)
        finished = False

        while written < n_frames:
            rem_buf = len(self._out_buf) - self._out_off
            if rem_buf <= 0:
                if finished:
                    break
                hop, pos, finished = self._produce_hop(src, pos, start_i, end_i, speed)
                self._out_buf = hop
                self._out_off = 0
                rem_buf = len(self._out_buf)
            take = min(n_frames - written, rem_buf)
            out[written : written + take] = self._out_buf[self._out_off : self._out_off + take]
            self._out_off += take
            written += take

        if self._fade_in_rem > 0 and written > 0:
            fl = min(written, self._fade_in_rem)
            done = self._fade_in_total - self._fade_in_rem
            ramp = np.linspace(done / self._fade_in_total, (done + fl) / self._fade_in_total, fl, dtype=np.float32)
            out[:fl] *= ramp
            self._fade_in_rem -= fl

        return out, min(float(end_i), pos), finished and (len(self._out_buf) - self._out_off) <= 0


def wsola_time_stretch(samples: Any, sample_rate: int, speed: float) -> Any:
    """Offline pitch-preserving WSOLA time-stretch (pure NumPy, ``speed`` in ``0.5..2.0``).

    Returns a 1D ``np.float32`` array whose duration is approximately ``len(samples) / speed``
    while preserving the original pitch.
    """
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32).ravel()
    if len(arr) == 0:
        return arr.copy()
    rate = max(0.25, min(4.0, float(speed)))
    if abs(rate - 1.0) < 1e-3:
        return arr.copy()

    eng = _WSOLAEngine(sample_rate)
    chunks: list[Any] = []
    pos = 0.0
    end_i = len(arr)
    block = max(eng.hs * 2, 1024)
    max_iters = int((len(arr) / rate) / block) + 16
    for _ in range(max_iters):
        blk, pos, done = eng.render_block(arr, pos, 0, end_i, block, rate)
        chunks.append(blk)
        if done:
            break
    if not chunks:
        return np.empty(0, dtype=np.float32)
    out = np.concatenate(chunks)
    target_len = max(1, int(round(len(arr) / rate)))
    if len(out) > target_len:
        out = out[:target_len]
    return out.astype(np.float32, copy=False)


# ---------------------------------------------------------------------------
# AudioWaveformWidget
# ---------------------------------------------------------------------------
class AudioWaveformWidget:
    """Interactive zoomable audio waveform widget with streaming playback, WSOLA speed control, seek & export.

    Optional runtime dependencies (imported lazily only when invoked):
    - ``sounddevice`` for streaming playback and microphone recording;
    - ``ffmpeg`` in PATH for MP3 encoding.
    """

    def __init__(
        self,
        id: str,
        *,
        label: TextOrFn = "",
        sample_rate: int = 16000,
        height: float = 104.0,
        allow_record: bool = False,
        allow_export: bool = True,
        show_fine_tune: bool = True,
        enable_shortcuts: bool = False,
        seek_step_s: float = 2.0,
        seek_fast_step_s: float = 5.0,
        speed_step: float = 0.1,
    ) -> None:
        self.id = id
        self.label = label
        self.sample_rate = max(8000, int(sample_rate))
        self.height = float(height)
        self.allow_record = bool(allow_record)
        self.allow_export = bool(allow_export)
        self.show_fine_tune = bool(show_fine_tune)
        self.enable_shortcuts = bool(enable_shortcuts)
        self.seek_step_s = max(0.1, float(seek_step_s))
        self.seek_fast_step_s = max(self.seek_step_s, float(seek_fast_step_s))
        self.speed_step = max(0.05, float(speed_step))

        self._samples: Any = None  # np.ndarray float32 1D
        self._status: str = ""
        self._lock = threading.Lock()
        self._play_lock = threading.Lock()

        # Recording state
        self._recording: bool = False
        self._rec_chunks: list[Any] = []
        self._rec_start: float = 0.0
        self._stream: Any = None

        # Streaming playback state (protected by _play_lock)
        self._out_stream: Any = None
        self._wsola: _WSOLAEngine | None = None
        self._playing: bool = False
        self._paused: bool = False
        self._play_speed: float = 1.0
        self._play_pos_sample: float = 0.0
        self._play_range_start_i: int = 0
        self._play_range_end_i: int = 0

        # Zoom/pan & selection state
        self._view_start: float = 0.0
        self._view_span: float = 1.0
        self._panning: bool = False
        self._pan_mouse_x: float = 0.0
        self._pan_start_view: float = 0.0
        self._selecting: bool = False
        self._sel_anchor_s: float = 0.0
        self._sel_start_s: float | None = None
        self._sel_end_s: float | None = None

        self._sel_s_slider = SteppedSlider(f"{id}_sel_s", "Start (s)", value=0.0, min_val=0.0, max_val=10.0, step=0.1, fmt="%.2f")
        self._sel_e_slider = SteppedSlider(f"{id}_sel_e", "End (s)", value=10.0, min_val=0.0, max_val=10.0, step=0.1, fmt="%.2f")

        self.selection_changed: Signal[[float | None, float | None]] = Signal()

    # ---- Public properties ----
    @property
    def samples(self) -> Any:
        return self._samples

    @property
    def duration_s(self) -> float:
        if self._samples is None or len(self._samples) == 0:
            return 0.0
        return len(self._samples) / float(max(1, self.sample_rate))

    @property
    def has_selection(self) -> bool:
        return (
            self._sel_start_s is not None
            and self._sel_end_s is not None
            and (self._sel_end_s - self._sel_start_s) >= 0.05
        )

    @property
    def selection(self) -> tuple[float | None, float | None]:
        return (self._sel_start_s, self._sel_end_s) if self.has_selection else (None, None)

    @property
    def is_playing(self) -> bool:
        with self._play_lock:
            return self._playing

    @property
    def is_paused(self) -> bool:
        with self._play_lock:
            return self._paused

    @property
    def playback_position_s(self) -> float:
        with self._play_lock:
            pos = self._play_pos_sample / float(max(1, self.sample_rate))
        return max(0.0, min(self.duration_s, pos))

    @property
    def playback_speed(self) -> float:
        with self._play_lock:
            return self._play_speed

    # ---- Audio data management ----
    def set_audio(self, samples: Any, sample_rate: int | None = None, *, status: str | None = None) -> None:
        """Load 1D float32 audio samples into the waveform widget."""
        import numpy as np

        self.stop()
        if samples is None or len(samples) == 0:
            self.clear()
            return
        self._samples = np.asarray(samples, dtype=np.float32).ravel()
        if sample_rate is not None:
            new_sr = max(8000, int(sample_rate))
            if new_sr != self.sample_rate:
                self.sample_rate = new_sr
                self._wsola = None
        self.reset_view_and_selection()
        self._status = status if status is not None else f"{self.duration_s:.2f}s @ {self.sample_rate}Hz"

    def clear(self) -> None:
        self.stop()
        self._samples = None
        self._status = ""
        self._sel_start_s = None
        self._sel_end_s = None
        self._view_start = 0.0
        self._view_span = 1.0
        with self._play_lock:
            self._play_pos_sample = 0.0
            self._play_range_start_i = 0
            self._play_range_end_i = 0

    def dispose(self) -> None:
        self.stop()
        if self._recording:
            self._stop_recording()

    def destroy(self) -> None:
        """Unified cleanup alias for ``dispose()`` (consistent with other resource-owning widgets)."""
        self.dispose()

    def reset_view_and_selection(self) -> None:
        self.stop()
        self._view_start = 0.0
        self._view_span = 1.0
        self._sel_start_s = None
        self._sel_end_s = None
        dur = max(0.1, self.duration_s)
        self._sel_s_slider.max_val = dur
        self._sel_e_slider.max_val = dur
        self._sel_s_slider.set_value(0.0)
        self._sel_e_slider.set_value(dur)

    def _active_range_samples(self) -> tuple[int, int]:
        if self._samples is None or len(self._samples) == 0:
            return 0, 0
        total = len(self._samples)
        if self.has_selection:
            dur = self.duration_s
            s_s = max(0.0, min(dur, float(self._sel_start_s)))  # type: ignore[arg-type]
            e_s = max(s_s, min(dur, float(self._sel_end_s)))    # type: ignore[arg-type]
            i0 = max(0, min(total, int(round(s_s * self.sample_rate))))
            i1 = max(i0, min(total, int(round(e_s * self.sample_rate))))
            return i0, i1
        return 0, total

    def active_slice(self) -> tuple[Any, float, float]:
        """Return ``(samples_slice, start_s, end_s)`` for the selected region or full audio."""
        if self._samples is None or len(self._samples) == 0:
            return None, 0.0, 0.0
        i0, i1 = self._active_range_samples()
        sr = float(max(1, self.sample_rate))
        return self._samples[i0:i1], i0 / sr, i1 / sr

    # ---- Streaming OutputStream playback API ----
    def _close_output_stream(self) -> None:
        st = self._out_stream
        self._out_stream = None
        if st is not None:
            try:
                st.stop()
            except Exception:
                pass
            try:
                st.close()
            except Exception:
                pass

    def _ensure_wsola(self) -> _WSOLAEngine:
        if self._wsola is None or self._wsola.sr != self.sample_rate:
            self._wsola = _WSOLAEngine(self.sample_rate)
        return self._wsola

    def play(self) -> None:
        """Start or resume streaming playback over the active selection or full audio."""
        if self._samples is None or len(self._samples) == 0 or self._recording:
            return
        i0, i1 = self._active_range_samples()
        if i1 <= i0:
            return

        wsola = self._ensure_wsola()
        with self._play_lock:
            self._play_range_start_i = i0
            self._play_range_end_i = i1
            if self._paused and i0 <= self._play_pos_sample < i1:
                # Resume seamlessly from paused position
                pass
            elif i0 <= self._play_pos_sample < (i1 - 1):
                # Start from current seeked playhead if inside active range
                pass
            else:
                self._play_pos_sample = float(i0)
            wsola.reset(fade_in=True)
            self._playing = True
            self._paused = False

        # Close any stale/finished OutputStream before opening a fresh one
        self._close_output_stream()
        try:
            import sounddevice as sd

            def _audio_cb(outdata: Any, frames: int, _time_info: Any, _status: Any) -> None:
                with self._play_lock:
                    if not self._playing or self._samples is None:
                        outdata.fill(0.0)
                        raise sd.CallbackStop()
                    blk, new_pos, finished = wsola.render_block(
                        self._samples,
                        self._play_pos_sample,
                        self._play_range_start_i,
                        self._play_range_end_i,
                        frames,
                        self._play_speed,
                    )
                    outdata[:, 0] = blk
                    if finished:
                        self._playing = False
                        self._paused = False
                        self._play_pos_sample = float(self._play_range_start_i)
                        raise sd.CallbackStop()
                    self._play_pos_sample = new_pos

            self._out_stream = sd.OutputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                blocksize=512,
                callback=_audio_cb,
            )
            self._out_stream.start()
        except Exception as exc:
            with self._play_lock:
                self._playing = False
                self._paused = False
            self._close_output_stream()
            self._status = f"Play error: {exc}"

    def pause(self) -> None:
        """Pause streaming playback while preserving the current playhead position."""
        with self._play_lock:
            if not self._playing:
                return
            self._playing = False
            self._paused = True
        self._close_output_stream()

    def toggle_play_pause(self) -> None:
        """Toggle between playing and paused states."""
        if self.is_playing:
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        """Stop playback and reset the playhead back to the start of the active range."""
        i0, _i1 = self._active_range_samples()
        with self._play_lock:
            self._playing = False
            self._paused = False
            self._play_pos_sample = float(i0)
            if self._wsola is not None:
                self._wsola.reset(fade_in=False)
        self._close_output_stream()

    def stop_playback(self) -> None:
        """Backward-compatible alias for ``stop()``."""
        self.stop()

    def seek(self, sec: float) -> None:
        """Seek playhead to absolute time ``sec`` (clamped to active selection or full audio)."""
        if self._samples is None or len(self._samples) == 0:
            return
        i0, i1 = self._active_range_samples()
        target_i = max(i0, min(max(i0, i1 - 1), int(round(float(sec) * self.sample_rate))))
        with self._play_lock:
            self._play_range_start_i = i0
            self._play_range_end_i = i1
            self._play_pos_sample = float(target_i)
            if self._wsola is not None:
                self._wsola.reset(fade_in=self._playing)

    def seek_relative(self, delta_sec: float) -> None:
        """Seek playhead relative to current position by ``delta_sec`` seconds."""
        self.seek(self.playback_position_s + float(delta_sec))

    def set_playback_speed(self, rate: float) -> None:
        """Set pitch-preserving playback speed (clamped to ``0.5x ~ 2.0x``)."""
        clamped = _clamp_speed(rate)
        with self._play_lock:
            if abs(clamped - self._play_speed) < 1e-4:
                return
            self._play_speed = clamped
            if self._wsola is not None:
                self._wsola.reset(fade_in=self._playing)

    # ---- Recording ----
    def _start_recording(self) -> None:
        self.stop()
        try:
            import sounddevice as sd

            self._rec_chunks.clear()
            self._rec_start = time.time()
            self._recording = True

            def _cb(indata: Any, _frames: int, _t: Any, _st: Any) -> None:
                if not self._recording:
                    return
                with self._lock:
                    self._rec_chunks.append(indata[:, 0].copy())

            self._stream = sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="float32", callback=_cb)
            self._stream.start()
            self._status = "Recording..."
        except Exception as exc:
            self._recording = False
            self._status = f"Mic error: {exc}"

    def _stop_recording(self) -> None:
        import numpy as np

        self._recording = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        with self._lock:
            if self._rec_chunks:
                self._samples = np.concatenate(self._rec_chunks).astype(np.float32)
                self.reset_view_and_selection()
                self._status = f"{self.duration_s:.2f}s @ {self.sample_rate}Hz"

    # ---- WAV / MP3 export ----
    def save_wav(self, path: str) -> None:
        """Save the active slice (or full audio) as 16-bit mono PCM WAV."""
        import numpy as np

        sl, _s, _e = self.active_slice()
        if not path or sl is None or len(sl) == 0:
            return
        if not path.lower().endswith(".wav"):
            path += ".wav"
        try:
            pcm16 = (np.clip(sl, -1.0, 1.0) * 32767.0).astype(np.int16)
            with wave.open(path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self.sample_rate)
                wf.writeframes(pcm16.tobytes())
            self._status = f"Saved {os.path.basename(path)}"
        except Exception as exc:
            self._status = f"WAV error: {exc}"

    def save_mp3(self, path: str) -> None:
        """Encode and save the active slice (or full audio) as VBR MP3 via ``ffmpeg`` in a background thread."""
        import numpy as np

        sl, _s, _e = self.active_slice()
        if not path or sl is None or len(sl) == 0:
            return
        if not path.lower().endswith(".mp3"):
            path += ".mp3"
        sr = self.sample_rate
        pcm16 = (np.clip(sl, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
        self._status = f"Encoding {os.path.basename(path)}..."

        def _worker() -> None:
            try:
                cmd = [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "s16le", "-ar", str(sr), "-ac", "1",
                    "-i", "pipe:0",
                    "-codec:a", "libmp3lame", "-q:a", "2",
                    path,
                ]
                proc = subprocess.run(cmd, input=pcm16, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
                if proc.returncode != 0:
                    err = proc.stderr.decode("utf-8", errors="ignore").strip()
                    self._status = f"MP3 error: {err[:90]}"
                else:
                    self._status = f"Saved {os.path.basename(path)}"
            except Exception as exc:
                self._status = f"MP3 error: {exc}"

        threading.Thread(target=_worker, daemon=True).start()

    @staticmethod
    def _fmt_sec(sec: float) -> str:
        s_clamped = max(0.0, float(sec))
        m = int(s_clamped // 60)
        s = s_clamped - m * 60
        return f"{m:02d}:{s:04.1f}"

    def _apply_zoom(self, factor: float, anchor_frac: float = 0.5) -> None:
        new_span = max(1.0 / 32.0, min(1.0, self._view_span / factor))
        center = self._view_start + anchor_frac * self._view_span
        self._view_span = new_span
        self._view_start = max(0.0, min(max(0.0, 1.0 - new_span), center - anchor_frac * new_span))

    # ---- Keyboard shortcuts (opt-in via enable_shortcuts=True) ----
    def _handle_shortcuts(self) -> None:
        if not self.enable_shortcuts:
            return
        if imgui.is_popup_open("", imgui.PopupFlags_.any_popup_id):
            return
        io = imgui.get_io()

        # 1. Global Alt shortcuts (active even inside text inputs; avoids Ctrl+Space / Ctrl+K)
        if io.key_alt and not io.key_ctrl:
            step = self.seek_fast_step_s if io.key_shift else self.seek_step_s
            if imgui.is_key_pressed(imgui.Key.p, False):
                self.toggle_play_pause()
                return
            if imgui.is_key_pressed(imgui.Key.left_arrow, True):
                self.seek_relative(-step)
                return
            if imgui.is_key_pressed(imgui.Key.right_arrow, True):
                self.seek_relative(step)
                return
            if imgui.is_key_pressed(imgui.Key.down_arrow, True):
                self.set_playback_speed(self.playback_speed - self.speed_step)
                return
            if imgui.is_key_pressed(imgui.Key.up_arrow, True):
                self.set_playback_speed(self.playback_speed + self.speed_step)
                return
            if imgui.is_key_pressed(imgui.Key._0, False) or imgui.is_key_pressed(imgui.Key.keypad0, False):
                self.set_playback_speed(1.0)
                return
            return

        # 2. Single-key shortcuts (only when no text input is focused)
        if io.want_text_input or io.key_ctrl or io.key_alt:
            return
        step = self.seek_fast_step_s if io.key_shift else self.seek_step_s
        if imgui.is_key_pressed(imgui.Key.space, False):
            self.toggle_play_pause()
        elif imgui.is_key_pressed(imgui.Key.left_arrow, True):
            self.seek_relative(-step)
        elif imgui.is_key_pressed(imgui.Key.right_arrow, True):
            self.seek_relative(step)
        elif imgui.is_key_pressed(imgui.Key.left_bracket, True):
            self.set_playback_speed(self.playback_speed - self.speed_step)
        elif imgui.is_key_pressed(imgui.Key.right_bracket, True):
            self.set_playback_speed(self.playback_speed + self.speed_step)
        elif imgui.is_key_pressed(imgui.Key.backslash, False):
            self.set_playback_speed(1.0)

    # ---- Rendering ----
    def render(
        self,
        *,
        height: float | None = None,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        import numpy as np

        th = current_theme(theme)
        lc = current_lang(lang)
        playing = self.is_playing
        paused = self.is_paused
        dur = self.duration_s
        pos_s = self.playback_position_s
        speed = self.playback_speed
        h = self.height if height is None else float(height)

        # Lazily clean up finished OutputStream on the UI thread
        if not playing and not paused and self._out_stream is not None:
            self._close_output_stream()

        has_audio = self._samples is not None and len(self._samples) > 0 and not self._recording
        if has_audio:
            self._handle_shortcuts()

        imgui.push_id(self.id)
        try:
            lbl = resolve_text(self.label)
            if lbl:
                imgui.text(lbl)
                if self._status:
                    imgui.same_line()
                    imgui.text_colored(th.text_muted, self._status)
            elif self._status:
                imgui.text_colored(th.text_muted, self._status)

            # Row 1: Record / Play-Pause / Stop / Seek -+ / Speed / Time / Export
            first_btn = True
            if self.allow_record:
                first_btn = False
                if not self._recording:
                    with accent_button(th):
                        if imgui.button(f"{_tr(lc, 'rec_start')}###rec_toggle"):
                            self._start_recording()
                else:
                    el = time.time() - self._rec_start
                    with danger_button(th):
                        if imgui.button(f"{_tr(lc, 'rec_stop')} ({el:.1f}s)###rec_toggle"):
                            self._stop_recording()

            if has_audio:
                if not first_btn:
                    imgui.same_line()
                first_btn = False

                # Play / Pause toggle button
                if playing:
                    with accent_button(th):
                        if imgui.button(f"{_tr(lc, 'pause')}###play_pause"):
                            self.pause()
                else:
                    with success_button(th):
                        if paused:
                            pl_lbl = _tr(lc, "resume")
                        else:
                            pl_lbl = _tr(lc, "play_sel") if self.has_selection else _tr(lc, "play")
                        if imgui.button(f"{pl_lbl}###play_pause"):
                            self.play()

                # Stop (reset to start) button
                imgui.same_line(0.0, 4.0)
                can_stop = playing or paused or pos_s > 1e-3
                imgui.begin_disabled(not can_stop)
                if imgui.button(f"{_tr(lc, 'stop')}###play_stop"):
                    self.stop()
                imgui.end_disabled()

                # Seek Back / Forward buttons
                imgui.same_line(0.0, 6.0)
                step_lbl = f"{self.seek_step_s:g}s"
                if imgui.button(f"-{step_lbl}###seek_back"):
                    self.seek_relative(-self.seek_step_s)
                tooltip(_tr(lc, "seek_back").format(s=self.seek_step_s))
                imgui.same_line(0.0, 3.0)
                if imgui.button(f"+{step_lbl}###seek_fwd"):
                    self.seek_relative(self.seek_step_s)
                tooltip(_tr(lc, "seek_fwd").format(s=self.seek_step_s))

                # Compact speed control: [-] [1.0x] [+]
                imgui.same_line(0.0, 8.0)
                imgui.begin_disabled(speed <= _MIN_SPEED + 1e-3)
                if imgui.button("-###spd_dn"):
                    self.set_playback_speed(speed - self.speed_step)
                imgui.end_disabled()
                imgui.same_line(0.0, 2.0)
                spd_txt = f"{speed:.1f}x###spd_rst"
                if abs(speed - 1.0) > 1e-3:
                    with accent_button(th):
                        spd_hit = imgui.button(spd_txt)
                else:
                    spd_hit = imgui.button(spd_txt)
                if spd_hit or (imgui.is_item_hovered() and imgui.is_mouse_clicked(imgui.MouseButton_.right)):
                    self.set_playback_speed(1.0)
                tooltip(_tr(lc, "speed_tip"))
                imgui.same_line(0.0, 2.0)
                imgui.begin_disabled(speed >= _MAX_SPEED - 1e-3)
                if imgui.button("+###spd_up"):
                    self.set_playback_speed(speed + self.speed_step)
                imgui.end_disabled()

                # Current / Total time display
                imgui.same_line(0.0, 8.0)
                imgui.align_text_to_frame_padding()
                imgui.text_colored(
                    th.accent if playing else th.text_muted,
                    f"{self._fmt_sec(pos_s)} / {self._fmt_sec(dur)}",
                )

                if self.allow_export:
                    imgui.same_line(0.0, 10.0)
                    wav_lbl = _tr(lc, "save_sel_wav") if self.has_selection else _tr(lc, "save_wav")
                    if imgui.button(wav_lbl):
                        dialogs = current_dialogs()
                        if dialogs is not None:
                            dialogs.save_file(_tr(lc, "dlg_wav"), filters=["WAV", "*.wav"], callback=self.save_wav)
                    imgui.same_line(0.0, 4.0)
                    mp3_lbl = _tr(lc, "save_sel_mp3") if self.has_selection else _tr(lc, "save_mp3")
                    if imgui.button(mp3_lbl):
                        dialogs = current_dialogs()
                        if dialogs is not None:
                            dialogs.save_file(_tr(lc, "dlg_mp3"), filters=["MP3", "*.mp3"], callback=self.save_mp3)

            if not has_audio and not self._recording:
                imgui.text_colored(th.text_muted, _tr(lc, "empty"))
                return

            # Row 2: Zoom & selection toolbar
            if has_audio:
                if imgui.small_button("-##zout"):
                    self._apply_zoom(1.0 / 1.4, 0.5)
                imgui.same_line(0.0, 3.0)
                imgui.text_colored(th.text_muted, f"{int(round((1.0 / max(1e-4, self._view_span)) * 100))}%")
                imgui.same_line(0.0, 3.0)
                if imgui.small_button("+##zin"):
                    self._apply_zoom(1.4, 0.5)
                imgui.same_line(0.0, 6.0)
                if imgui.small_button(_tr(lc, "fit")):
                    self._view_start = 0.0
                    self._view_span = 1.0
                if self.has_selection:
                    imgui.same_line(0.0, 8.0)
                    if imgui.small_button(_tr(lc, "clear_sel")):
                        self._sel_start_s = None
                        self._sel_end_s = None
                        self.selection_changed.emit(None, None)
                    imgui.same_line(0.0, 6.0)
                    s_s, e_s = float(self._sel_start_s), float(self._sel_end_s)  # type: ignore[arg-type]
                    imgui.text_colored(th.amber, f"{_tr(lc, 'sel_range')}: {self._fmt_sec(s_s)} ~ {self._fmt_sec(e_s)} ({e_s - s_s:.2f}s)")
                else:
                    imgui.same_line(0.0, 8.0)
                    imgui.text_colored(th.text_muted, _tr(lc, "hint"))

            # Waveform canvas
            avail_w = max(140.0, imgui.get_content_region_avail().x)
            ruler_h = 18.0
            p0 = imgui.get_cursor_screen_pos()
            p1 = ImVec2(p0.x + avail_w, p0.y + h)
            dl = imgui.get_window_draw_list()

            imgui.invisible_button(
                f"##wave_hit_{self.id}",
                ImVec2(avail_w, h),
                imgui.ButtonFlags_.mouse_button_left
                | imgui.ButtonFlags_.mouse_button_right
                | imgui.ButtonFlags_.mouse_button_middle,
            )
            hovered = imgui.is_item_hovered()

            if has_audio and dur > 0.0:
                if hovered:
                    wheel = imgui.get_io().mouse_wheel
                    if abs(wheel) > 1e-4:
                        mp = imgui.get_mouse_pos()
                        frac = max(0.0, min(1.0, (mp.x - p0.x) / avail_w))
                        self._apply_zoom(1.25 if wheel > 0 else (1.0 / 1.25), frac)

                pan_down = imgui.is_mouse_down(imgui.MouseButton_.right) or imgui.is_mouse_down(imgui.MouseButton_.middle)
                pan_click = imgui.is_mouse_clicked(imgui.MouseButton_.right) or imgui.is_mouse_clicked(imgui.MouseButton_.middle)
                if hovered and pan_click:
                    self._panning = True
                    self._pan_mouse_x = imgui.get_mouse_pos().x
                    self._pan_start_view = self._view_start
                if self._panning:
                    if pan_down:
                        dx_frac = (imgui.get_mouse_pos().x - self._pan_mouse_x) / avail_w
                        self._view_start = max(0.0, min(max(0.0, 1.0 - self._view_span), self._pan_start_view - dx_frac * self._view_span))
                    else:
                        self._panning = False

                if hovered and imgui.is_mouse_clicked(imgui.MouseButton_.left):
                    mp = imgui.get_mouse_pos()
                    fx = max(0.0, min(1.0, (mp.x - p0.x) / avail_w))
                    t_s = (self._view_start + fx * self._view_span) * dur
                    # Clicking the top time ruler seeks directly without modifying selection
                    if mp.y <= p0.y + ruler_h:
                        self.seek(t_s)
                    else:
                        self._selecting = True
                        self._sel_anchor_s = t_s
                        self._sel_start_s = t_s
                        self._sel_end_s = t_s
                if self._selecting:
                    if imgui.is_mouse_down(imgui.MouseButton_.left):
                        mp = imgui.get_mouse_pos()
                        fx = max(0.0, min(1.0, (mp.x - p0.x) / avail_w))
                        t_s = (self._view_start + fx * self._view_span) * dur
                        self._sel_start_s = min(self._sel_anchor_s, t_s)
                        self._sel_end_s = max(self._sel_anchor_s, t_s)
                        self._sel_s_slider.set_value(self._sel_start_s)
                        self._sel_e_slider.set_value(self._sel_end_s)
                    else:
                        self._selecting = False
                        if self._sel_start_s is not None and self._sel_end_s is not None and (self._sel_end_s - self._sel_start_s) < 0.05:
                            # Single click on waveform -> clear selection & seek playhead to clicked time
                            click_t = self._sel_anchor_s
                            self._sel_start_s = None
                            self._sel_end_s = None
                            self.seek(click_t)
                        self.selection_changed.emit(self._sel_start_s, self._sel_end_s)

            # Background, ruler, center axis
            dl.add_rect_filled(p0, p1, u32(th.surface_alt), 4.0)
            dl.add_rect_filled(p0, ImVec2(p1.x, p0.y + ruler_h), u32(with_alpha(th.card_bg, 0.85)), 4.0)
            dl.add_rect(p0, p1, u32(th.border), 4.0, 1.0)
            wave_top = p0.y + ruler_h
            wave_h = h - ruler_h
            mid_y = wave_top + wave_h * 0.5
            dl.add_line(ImVec2(p0.x, mid_y), ImVec2(p1.x, mid_y), u32(with_alpha(th.border, 0.6)), 1.0)

            if dur > 0.0 and not self._recording:
                v0_s = self._view_start * dur
                v1_s = (self._view_start + self._view_span) * dur
                n_ticks = max(3, min(7, int(avail_w // 85)))
                for ti in range(n_ticks):
                    frac = ti / max(1, n_ticks - 1)
                    tx = p0.x + frac * (avail_w - 42.0) + 4.0
                    dl.add_text(ImVec2(tx, p0.y + 2.0), u32(th.text_muted), self._fmt_sec(v0_s + frac * (v1_s - v0_s)))

            samples = self._samples
            if self._recording:
                with self._lock:
                    if self._rec_chunks:
                        samples = np.concatenate(self._rec_chunks[-16:])
            if samples is not None and len(samples) > 0:
                if self._recording:
                    vis = samples
                else:
                    s_i0 = int(round(self._view_start * len(samples)))
                    s_i1 = max(s_i0 + 1, int(round((self._view_start + self._view_span) * len(samples))))
                    vis = samples[s_i0:s_i1]
                n_bars = max(40, min(260, int(avail_w // 2.5)))
                step = max(1, len(vis) // n_bars)
                bar_w = avail_w / n_bars
                col_main = u32(th.red if self._recording else th.accent)
                for i in range(n_bars):
                    seg = vis[i * step : (i + 1) * step]
                    if len(seg) == 0:
                        break
                    amp = float(np.max(np.abs(seg)))
                    bh = max(1.0, min(wave_h * 0.44, amp * wave_h * 0.44))
                    x = p0.x + i * bar_w + bar_w * 0.5
                    dl.add_line(ImVec2(x, mid_y - bh), ImVec2(x, mid_y + bh), col_main, 1.5)

            if self.has_selection and dur > 0.0 and not self._recording:
                v0_s = self._view_start * dur
                v_dur = max(1e-4, self._view_span * dur)
                sx0 = p0.x + max(0.0, min(1.0, (float(self._sel_start_s) - v0_s) / v_dur)) * avail_w  # type: ignore[arg-type]
                sx1 = p0.x + max(0.0, min(1.0, (float(self._sel_end_s) - v0_s) / v_dur)) * avail_w    # type: ignore[arg-type]
                if sx1 > sx0 + 1.0:
                    dl.add_rect_filled(ImVec2(sx0, wave_top), ImVec2(sx1, p1.y), u32(with_alpha(th.amber, 0.24)), 0.0)
                    dl.add_line(ImVec2(sx0, wave_top), ImVec2(sx0, p1.y), u32(th.amber), 2.0)
                    dl.add_line(ImVec2(sx1, wave_top), ImVec2(sx1, p1.y), u32(th.amber), 2.0)

            # Playhead red line (shown while playing, paused, or seeked away from 0)
            if has_audio and dur > 0.0 and (playing or paused or pos_s > 1e-3):
                v0_s = self._view_start * dur
                v_dur = max(1e-4, self._view_span * dur)
                frac = (pos_s - v0_s) / v_dur
                if 0.0 <= frac <= 1.0:
                    px = p0.x + frac * avail_w
                    dl.add_line(ImVec2(px, p0.y), ImVec2(px, p1.y), u32(th.red), 2.0)
                    dl.add_triangle_filled(
                        ImVec2(px - 5.0, p0.y),
                        ImVec2(px + 5.0, p0.y),
                        ImVec2(px, p0.y + 7.0),
                        u32(th.red),
                    )

            if self.show_fine_tune and has_audio and dur > 0.1:
                self._sel_s_slider.label = _tr(lc, "sel_start")
                self._sel_e_slider.label = _tr(lc, "sel_end")
                if imgui.tree_node(_tr(lc, "fine_tune")):
                    if self._sel_s_slider.render(theme=th):
                        s_v = float(self._sel_s_slider.value)
                        e_v = max(s_v + 0.1, float(self._sel_e_slider.value))
                        self._sel_e_slider.set_value(min(dur, e_v))
                        self._sel_start_s = s_v
                        self._sel_end_s = float(self._sel_e_slider.value)
                        self.selection_changed.emit(self._sel_start_s, self._sel_end_s)
                    if self._sel_e_slider.render(theme=th):
                        e_v = float(self._sel_e_slider.value)
                        s_v = min(e_v - 0.1, float(self._sel_s_slider.value))
                        self._sel_s_slider.set_value(max(0.0, s_v))
                        self._sel_start_s = float(self._sel_s_slider.value)
                        self._sel_end_s = e_v
                        self.selection_changed.emit(self._sel_start_s, self._sel_end_s)
                    imgui.tree_pop()
        finally:
            imgui.pop_id()
