"""Edge metrics JSON becomes FaceSighting; empty faces → zero seats."""

from worker.edge_metrics import sightings_from_edge_payload
from worker.face_registrar import FaceSeatRegistrar


def test_edge_payload_builds_sighting():
    payload = {
        "time_sec": 1.2,
        "frame_width": 640,
        "frame_height": 480,
        "faces": [
            {
                "bbox": [100, 80, 220, 240],
                "eyes_visible": True,
                "face_width_px": 90,
                "yaw_deg": 5.0,
                "pitch_deg": 2.0,
                "landmarks6": [
                    [160, 140],
                    [160, 220],
                    [120, 130],
                    [200, 130],
                    [140, 190],
                    [180, 190],
                ],
            }
        ],
    }
    sights = sightings_from_edge_payload(payload)
    assert len(sights) == 1
    assert sights[0].eyes_visible is True
    assert sights[0].bbox_xyxy[0] == 100


def test_zero_faces_means_zero_seats():
    sights = sightings_from_edge_payload(
        {"time_sec": 0.5, "frame_width": 640, "frame_height": 480, "faces": []}
    )
    assert sights == []
    reg = FaceSeatRegistrar()
    reg.update(sights, time_sec=0.5, frame_width=640, frame_height=480)
    assert reg.locked_ids() == []


def test_bad_payload_safe():
    assert sightings_from_edge_payload({}) == []
    assert sightings_from_edge_payload({"faces": "nope"}) == []


def test_edge_quality_note_marks_unobservable_after_lock():
    from worker.face_registrar import FaceSeatRegistrar, FaceSighting

    reg = FaceSeatRegistrar(stable_sec=0.5)
    box = (100.0, 80.0, 220.0, 240.0)
    for i in range(4):
        t = i * 0.4
        reg.update(
            [
                FaceSighting(
                    bbox_xyxy=box,
                    eyes_visible=True,
                    time_sec=t,
                    yaw_deg=0.0,
                    pitch_deg=0.0,
                    face_width_px=90.0,
                )
            ],
            time_sec=t,
            frame_width=640,
            frame_height=480,
        )
    assert "P1" in reg.locked_ids()
    reg.update(
        [
            FaceSighting(
                bbox_xyxy=box,
                eyes_visible=True,
                time_sec=2.0,
                yaw_deg=0.0,
                pitch_deg=0.0,
                face_width_px=90.0,
                quality_note="poor_lighting",
            )
        ],
        time_sec=2.0,
        frame_width=640,
        frame_height=480,
    )
    feats = reg.to_features(2.0)
    assert feats and feats[0].data_quality_note == "poor_lighting"
    assert feats[0].tier is None
