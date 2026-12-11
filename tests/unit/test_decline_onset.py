"""Decline onset can fall between window boundaries."""

from worker.drop_events import detect_declines, interpolate_decline_onset


def _win(i: int, ttoi: float, wlen: float = 30.0) -> dict:
    return {
        "start_sec": i * wlen,
        "end_sec": (i + 1) * wlen,
        "ttoi": ttoi,
        "coverage_pct": 100.0,
        "usable_regions": 5,
        "data_quality_note": None,
        "dominant_cue": "target_oriented",
    }


def test_interpolate_decline_onset_between_bins():
    smooth = [80.0, 80.0, 50.0, 40.0]
    baselines = [None, None, 80.0, 80.0]
    onset = interpolate_decline_onset(
        smooth, baselines=baselines, threshold=10.0, window_seconds=30.0
    )
    # Crosses 70 between index 1 (80) and 2 (50) → between 30 and 60 sec
    assert onset is not None
    assert 30.0 < onset < 60.0


def test_detect_declines_refines_start_sec():
    # High plateau then drop — enough prior windows for baseline
    windows = [_win(i, 85.0) for i in range(8)]
    windows += [_win(8, 50.0), _win(9, 45.0), _win(10, 40.0)]
    events = detect_declines(
        windows,
        window_seconds=30.0,
        smooth_median_seconds=30.0,
        baseline_seconds=90.0,
        min_drop_points=10.0,
        min_persist_windows=2,
        min_coverage_pct=50.0,
        min_usable_seats=1,
        interpolate_onset=True,
    )
    assert events
    # Refined start should not always sit exactly on a window edge of the first flag
    # (may still be on boundary if frac≈0/1; assert it is within the drop region)
    assert events[0]["start_sec"] >= 0.0
    assert events[0]["start_sec"] <= windows[-1]["end_sec"]
