"""Uniform resampling stops timestamp bursts from overweighting TTOI."""

from worker.aggregation import aggregate_windows, resample_features
from worker.features import SeatFrameFeature


def _f(t: float, oriented: bool, seat: str = "P1") -> SeatFrameFeature:
    return SeatFrameFeature(
        seat_id=seat,
        time_sec=t,
        occupied=True,
        target_oriented=oriented,
        yaw_prime_deg=0.0 if oriented else 50.0,
        tier=2,
    )


def test_burst_does_not_dominate_resample():
    # Five samples in 0.2s (all oriented) then steady not-oriented.
    feats = [_f(0.01 * i, True) for i in range(5)]
    feats += [_f(1.0 + 0.4 * i, False) for i in range(8)]
    resampled = resample_features(feats, target_interval_sec=0.4)
    times = [f.time_sec for f in resampled]
    # Grid spacing ~0.4; burst collapses so we have fewer samples than raw
    assert len(resampled) < len(feats)
    assert min(times) >= 0.0
    # At most one sample in the burst window [0, 0.2]
    assert sum(1 for t in times if t <= 0.2) <= 1


def test_aggregate_burst_ttoi_not_near_100():
    feats = [_f(0.02 * i, True) for i in range(10)]  # burst oriented
    feats += [_f(2.0 + 0.5 * i, False) for i in range(20)]  # long not-oriented
    wins = aggregate_windows(
        feats,
        expected_seat_ids=["P1"],
        window_seconds=30.0,
        sample_interval_sec=0.5,
        min_usable_seats=1,
        min_coverage_pct=1.0,
        min_usable_sample_frac=0.2,
        partial_window_min_seconds=5.0,
    )
    assert wins
    ttoi = wins[0]["ttoi"]
    assert ttoi is not None
    # Without resample, burst of 10 oriented could inflate; with resample stay low.
    assert ttoi < 40.0
