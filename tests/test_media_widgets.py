"""Unit tests for Tier-1 media & ergonomic widgets ported to imgui-kit."""

from __future__ import annotations

import os
import tempfile

import numpy as np
import pytest

from imgui_kit import (
    AudioWaveformWidget,
    DataGrid,
    ImageCompareView,
    InteractiveImageCanvas,
    SteppedSlider,
    SvgViewer,
    repair_svg_xml,
    rows_to_csv,
    save_rows_csv,
)


def test_stepped_slider_clamping_and_signals():
    seen: list[float | int] = []
    sl = SteppedSlider("##sl", "Gain", value=1.0, min_val=0.5, max_val=2.0, step=0.1, on_change=seen.append)
    assert sl.value == pytest.approx(1.0)
    sl.set_value(5.0, emit=True)
    assert sl.value == pytest.approx(2.0)
    assert seen == [2.0]
    sl.set_value(0.1, emit=True)
    assert sl.value == pytest.approx(0.5)

    sl_i = SteppedSlider("##sli", "Steps", value=4, min_val=1, max_val=10, step=1, is_int=True)
    sl_i.set_value(7.6)
    assert sl_i.value == 8 and isinstance(sl_i.value, int)


def test_csv_helpers_and_datagrid_export():
    rows = [{"name": "alpha", "score": 0.95}, {"name": "beta", "score": 0.80}]
    csv_txt = rows_to_csv(rows)
    assert "name,score" in csv_txt
    assert "alpha,0.95" in csv_txt

    grid = DataGrid("##g", rows, show_csv_actions=True)
    assert "beta,0.8" in grid.export_csv()
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "out")
        grid.save_csv(p)
        assert os.path.isfile(p + ".csv")
        content = open(p + ".csv", encoding="utf-8-sig").read()
        assert "alpha,0.95" in content


def test_audio_waveform_slice_and_wav_export():
    sr = 24000
    t = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
    wav = 0.3 * np.sin(2.0 * np.pi * 440.0 * t)
    w = AudioWaveformWidget("##aw", sample_rate=sr)
    w.set_audio(wav, sr)
    assert w.duration_s == pytest.approx(2.0, abs=1e-3)
    assert not w.has_selection

    w._sel_start_s = 0.5
    w._sel_end_s = 1.5
    assert w.has_selection
    sl, s0, s1 = w.active_slice()
    assert len(sl) == sr
    assert s0 == pytest.approx(0.5) and s1 == pytest.approx(1.5)

    with tempfile.TemporaryDirectory() as td:
        wp = os.path.join(td, "clip.wav")
        w.save_wav(wp)
        assert os.path.isfile(wp) and os.path.getsize(wp) == sr * 2 + 44


def test_svg_repair_and_viewer():
    trunc = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><g><path d="M10 10 L90 10 L50 90 c1.2\n</svg>'
    repaired = repair_svg_xml(trunc)
    assert repaired.endswith("</g></svg>")
    assert '"/>' in repaired

    viewer = SvgViewer("##sv", render_size=128)
    valid = '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="#3B82F6"/></svg>'
    viewer.set_svg(valid)
    assert viewer.has_svg
    if viewer._rgba_raw is not None:
        assert viewer._rgba_raw.shape[2] == 4
        assert int((viewer._rgba_raw[:, :, 3] > 0).sum()) > 100


def test_image_canvas_and_compare_instantiation():
    c = InteractiveImageCanvas("##ic", title="Test")
    assert not c.has_image and c.image_size == (0, 0)
    cmp_v = ImageCompareView("##cmp")
    assert cmp_v.height == 340.0
