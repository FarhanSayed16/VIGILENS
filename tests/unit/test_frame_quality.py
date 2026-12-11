"""Frame quality gates mark bad frames; good faces stay measurable."""

import numpy as np

from worker.frame_quality import (
    StillnessTracker,
    assess_frame_quality,
    face_contrast,
    frame_luma,
)


def _solid(val: int, h=120, w=160) -> np.ndarray:
    return np.full((h, w, 3), val, dtype=np.uint8)


def test_dark_frame_not_usable():
    frame = _solid(5)
    q = assess_frame_quality(frame, face_crop_bgr=frame)
    assert q.usable is False
    assert q.quality_note() == "poor_lighting"


def test_bright_washed_contrast_fails():
    # Nearly flat mid-grey → low contrast
    frame = _solid(180)
    q = assess_frame_quality(frame, face_crop_bgr=frame, contrast_min_std=15.0)
    assert q.contrast_ok is False
    assert q.quality_note() == "low_contrast"


def test_good_face_crop_usable():
    rng = np.random.default_rng(0)
    crop = rng.integers(40, 200, size=(80, 60, 3), dtype=np.uint8)
    q = assess_frame_quality(crop, face_crop_bgr=crop)
    assert q.luma_ok is True
    assert q.contrast_ok is True
    assert q.usable is True
    assert q.quality_note() is None


def test_stillness_tracker_flags_motion():
    tr = StillnessTracker(window_sec=1.0, max_motion_ratio=0.35, min_samples=5)
    # Jump nose by large amounts relative to face width 100
    ok = True
    for i in range(6):
        ok = tr.update(i * 0.15, float(i * 80), 50.0, 100.0)
    assert ok is False


def test_frame_luma_and_contrast_helpers():
    assert frame_luma(_solid(0)) < 1.0
    assert face_contrast(_solid(128)) < 1.0
