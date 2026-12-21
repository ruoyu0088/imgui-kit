"""Interactive zoomable AudioWaveformWidget with region selection, playback, optional recording & WAV/MP3 export."""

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
from .stepped_slider import SteppedSlider

_AUDIO_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "empty": "暂无音频",
        "play_all": "播放全部",
        "play_sel": "播放选区",
        "stop": "停止播放",
        "rec_start": "开始录音",
        "rec_stop": "停止录音",
        "save_wav": "保存 WAV",
        "save_sel_wav": "保存选区 WAV",
        "save_mp3": "保存 MP3",
        "save_sel_mp3": "保存选区 MP3",
        "fit": "全部(1x)",
        "clear_sel": "清除选区",
        "hint": "左键拖选片段 | 滚轮缩放 | 右键平移",
        "sel_range": "已选",
        "fine_tune": "精确选区时间微调（键盘步进）",
        "sel_start": "选区起点 (秒)",
        "sel_end": "选区终点 (秒)",
        "dlg_wav": "保存音频为 WAV",
        "dlg_mp3": "保存音频为 MP3",
    },
    "en": {
        "empty": "No audio loaded",
        "play_all": "Play All",
        "play_sel": "Play Selection",
        "stop": "Stop",
        "rec_start": "Record",
        "rec_stop": "Stop Rec",
        "save_wav": "Save WAV",
        "save_sel_wav": "Save Selection WAV",
        "save_mp3": "Save MP3",
        "save_sel_mp3": "Save Selection MP3",
        "fit": "Fit (1x)",
        "clear_sel": "Clear Selection",
        "hint": "Left drag: Select | Wheel: Zoom | Right drag: Pan",
        "sel_range": "Selected",
        "fine_tune": "Fine-Tune Selection (Keyboard)",
        "sel_start": "Start (s)",
        "sel_end": "End (s)",
        "dlg_wav": "Save Audio as WAV",
        "dlg_mp3": "Save Audio as MP3",
    },
    "ja": {
        "empty": "音声なし",
        "play_all": "全体再生",
        "play_sel": "選択範囲再生",
        "stop": "停止",
        "rec_start": "録音開始",
        "rec_stop": "録音停止",
        "save_wav": "WAV 保存",
        "save_sel_wav": "選択 WAV 保存",
        "save_mp3": "MP3 保存",
        "save_sel_mp3": "選択 MP3 保存",
        "fit": "全体(1x)",
        "clear_sel": "選択解除",
        "hint": "左ドラッグ: 範囲選択 | ホイール: ズーム | 右ドラッグ: 移動",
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


class AudioWaveformWidget:
    """Interactive zoomable audio waveform widget with time ruler, region selection, playback & export.

    Optional runtime dependencies (imported lazily only when invoked):
    - ``sounddevice`` for playback and microphone recording;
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
    ) -> None:
        self.id = id
        self.label = label
        self.sample_rate = max(8000, int(sample_rate))
        self.height = float(height)
        self.allow_record = bool(allow_record)
        self.allow_export = bool(allow_export)
        self.show_fine_tune = bool(show_fine_tune)

        self._samples: Any = None  # np.ndarray float32 1D
        self._status: str = ""
        self._lock = threading.Lock()

        # Recording state
        self._recording: bool = False
        self._rec_chunks: list[Any] = []
        self._rec_start: float = 0.0
        self._stream: Any = None

        # Playback state
        self._playing: bool = False
        self._play_wall_start: float = 0.0
        self._play_from_s: float = 0.0
        self._play_to_s: float = 0.0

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
        if not self._playing:
            return False
        elapsed = time.perf_counter() - self._play_wall_start
        if elapsed >= max(0.05, self._play_to_s - self._play_from_s):
            self._playing = False
            return False
        return True

    def set_audio(self, samples: Any, sample_rate: int | None = None, *, status: str | None = None) -> None:
        """Load 1D float32 audio samples into the waveform widget."""
        import numpy as np

        self.stop_playback()
        if samples is None or len(samples) == 0:
            self.clear()
            return
        self._samples = np.asarray(samples, dtype=np.float32).ravel()
        if sample_rate is not None:
            self.sample_rate = max(8000, int(sample_rate))
        self.reset_view_and_selection()
        self._status = status if status is not None else f"{self.duration_s:.2f}s @ {self.sample_rate}Hz"

    def clear(self) -> None:
        self.stop_playback()
        self._samples = None
        self._status = ""
        self._sel_start_s = None
        self._sel_end_s = None
        self._view_start = 0.0
        self._view_span = 1.0

    def dispose(self) -> None:
        self.stop_playback()
        if self._recording:
            self._stop_recording()

    def reset_view_and_selection(self) -> None:
        self.stop_playback()
        self._view_start = 0.0
        self._view_span = 1.0
        self._sel_start_s = None
        self._sel_end_s = None
        dur = max(0.1, self.duration_s)
        self._sel_s_slider.max_val = dur
        self._sel_e_slider.max_val = dur
        self._sel_s_slider.set_value(0.0)
        self._sel_e_slider.set_value(dur)

    def active_slice(self) -> tuple[Any, float, float]:
        """Return ``(samples_slice, start_s, end_s)`` for the selected region or full audio."""
        if self._samples is None or len(self._samples) == 0:
            return None, 0.0, 0.0
        dur = self.duration_s
        if self.has_selection:
            s_s = max(0.0, min(dur, float(self._sel_start_s)))  # type: ignore[arg-type]
            e_s = max(s_s, min(dur, float(self._sel_end_s)))    # type: ignore[arg-type]
            i0 = max(0, min(len(self._samples), int(round(s_s * self.sample_rate))))
            i1 = max(i0, min(len(self._samples), int(round(e_s * self.sample_rate))))
            return self._samples[i0:i1], s_s, e_s
        return self._samples, 0.0, dur

    def play(self) -> None:
        sl, s_s, e_s = self.active_slice()
        if sl is None or len(sl) == 0:
            return
        try:
            import sounddevice as sd
            sd.stop()
            sd.play(sl, self.sample_rate)
            self._playing = True
            self._play_wall_start = time.perf_counter()
            self._play_from_s = s_s
            self._play_to_s = e_s
        except Exception as exc:
            self._playing = False
            self._status = f"Play error: {exc}"

    def stop_playback(self) -> None:
        if self._playing:
            self._playing = False
            try:
                import sounddevice as sd
                sd.stop()
            except Exception:
                pass

    def _start_recording(self) -> None:
        self.stop_playback()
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
        dur = self.duration_s
        h = self.height if height is None else float(height)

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

            # Row 1: Record / Play-Stop / Export WAV & MP3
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

            has_audio = self._samples is not None and len(self._samples) > 0 and not self._recording
            if has_audio:
                if not first_btn:
                    imgui.same_line()
                first_btn = False
                if not playing:
                    with success_button(th):
                        pl_lbl = _tr(lc, "play_sel") if self.has_selection else _tr(lc, "play_all")
                        if imgui.button(f"{pl_lbl}###play_toggle"):
                            self.play()
                else:
                    cur_s = min(self._play_to_s, self._play_from_s + (time.perf_counter() - self._play_wall_start))
                    with danger_button(th):
                        if imgui.button(f"{_tr(lc, 'stop')} ({self._fmt_sec(cur_s)})###play_toggle"):
                            self.stop_playback()

                if self.allow_export:
                    imgui.same_line()
                    wav_lbl = _tr(lc, "save_sel_wav") if self.has_selection else _tr(lc, "save_wav")
                    if imgui.button(wav_lbl):
                        dialogs = current_dialogs()
                        if dialogs is not None:
                            dialogs.save_file(_tr(lc, "dlg_wav"), filters=["WAV", "*.wav"], callback=self.save_wav)
                    imgui.same_line()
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
                            self._sel_start_s = None
                            self._sel_end_s = None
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

            if playing and dur > 0.0:
                cur_s = min(self._play_to_s, self._play_from_s + (time.perf_counter() - self._play_wall_start))
                v0_s = self._view_start * dur
                v_dur = max(1e-4, self._view_span * dur)
                frac = (cur_s - v0_s) / v_dur
                if 0.0 <= frac <= 1.0:
                    px = p0.x + frac * avail_w
                    dl.add_line(ImVec2(px, wave_top), ImVec2(px, p1.y), u32(th.red), 2.0)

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
