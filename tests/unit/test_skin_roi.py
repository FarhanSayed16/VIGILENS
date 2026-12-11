"""Forehead ROI luma differs from full-frame when the background is bright."""

import numpy as np

from worker.skin_roi import FOREHEAD_IDX, forehead_luma, sample_roi_mean_bgr


def test_forehead_luma_ignores_bright_background():
    h, w = 240, 320
    frame = np.full((h, w, 3), 250, dtype=np.uint8)  # bright background
    # Place landmarks in a dark forehead region
    lm = np.zeros((478, 2), dtype=np.float64)
    # Default all to center-ish dark box area
    for i in range(478):
        lm[i] = [160.0, 80.0]
    for idx in FOREHEAD_IDX:
        # Spread points across a dark rectangle
        lm[idx] = [
            140 + (idx % 5) * 8,
            50 + (idx % 4) * 6,
        ]
    x0, y0, x1, y1 = 120, 40, 200, 100
    frame[y0:y1, x0:x1] = (40, 40, 40)
    full = float(np.mean(frame))
    face = forehead_luma(frame, lm)
    assert face is not None
    assert face < 100
    assert full > 200
    assert face < full - 50


def test_sample_roi_none_when_too_few_pixels():
    frame = np.zeros((20, 20, 3), dtype=np.uint8)
    lm = np.zeros((478, 2), dtype=np.float64)
    for idx in FOREHEAD_IDX:
        lm[idx] = [1.0, 1.0]
    assert sample_roi_mean_bgr(frame, lm, FOREHEAD_IDX) is None
