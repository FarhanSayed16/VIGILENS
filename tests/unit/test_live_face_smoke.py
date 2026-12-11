"""Live-path smoke: edge metrics → lock P1 → quality unobservable → zero faces."""

from worker.config import (
    load_config,
    min_coverage_pct,
    min_usable_sample_frac,
    min_usable_seats,
    partial_window_min_seconds,
)
from worker.edge_metrics import sightings_from_edge_payload
from worker.face_registrar import FaceSeatRegistrar


def _edge_face(t: float, *, quality_note=None, shift: float = 0.0):
    return {
        "time_sec": t,
        "frame_width": 640,
        "frame_height": 480,
        "faces": [
            {
                "bbox": [100 + shift, 80, 220 + shift, 240],
                "eyes_visible": True,
                "face_width_px": 90,
                "yaw_deg": 0.0,
                "pitch_deg": 0.0,
                "quality_note": quality_note,
                "landmarks6": [
                    [160 + shift, 140],
                    [160 + shift, 220],
                    [120 + shift, 130],
                    [200 + shift, 130],
                    [140 + shift, 190],
                    [180 + shift, 190],
                ],
            }
        ],
    }


def test_edge_metrics_lock_p1_after_stillness():
    reg = FaceSeatRegistrar(stable_sec=1.5)
    for i in range(6):
        t = i * 0.5
        sights = sightings_from_edge_payload(_edge_face(t))
        reg.update(sights, time_sec=t, frame_width=640, frame_height=480)
    assert reg.locked_ids() == ["P1"]
    feats = reg.to_features(3.0)
    assert len(feats) == 1
    assert feats[0].seat_id == "P1"
    assert feats[0].is_observable()


def test_quality_note_after_lock_is_unobservable():
    reg = FaceSeatRegistrar(stable_sec=1.0)
    for i in range(5):
        t = i * 0.4
        sights = sightings_from_edge_payload(_edge_face(t))
        reg.update(sights, time_sec=t, frame_width=640, frame_height=480)
    assert "P1" in reg.locked_ids()
    sights = sightings_from_edge_payload(_edge_face(3.0, quality_note="camera_moving"))
    reg.update(sights, time_sec=3.0, frame_width=640, frame_height=480)
    feats = reg.to_features(3.0)
    assert feats[0].tier is None
    assert feats[0].data_quality_note == "camera_moving"


def test_zero_edge_faces_zero_seats():
    reg = FaceSeatRegistrar()
    sights = sightings_from_edge_payload(
        {"time_sec": 0.0, "frame_width": 640, "frame_height": 480, "faces": []}
    )
    reg.update(sights, time_sec=0.0, frame_width=640, frame_height=480)
    assert reg.locked_ids() == []
    assert reg.to_features(0.0) == []


def test_live_config_accessors_match_yaml():
    cfg = load_config()
    assert min_usable_seats(cfg) == 1
    assert min_coverage_pct(cfg) == 70.0
    assert abs(min_usable_sample_frac(cfg) - 0.35) < 1e-6
    assert abs(partial_window_min_seconds(cfg) - 15.0) < 1e-6
