"""
Convert phone edge-landmark JSON into FaceSighting objects.

No images. No embeddings. Session-only orientation inputs.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from worker.face_registrar import FaceSighting
from worker.vision_mediapipe import (
    IDX_2D,
    IDX_CHIN,
    IDX_LEFT_EYE_OUTER,
    IDX_MOUTH_LEFT,
    IDX_MOUTH_RIGHT,
    IDX_NOSE,
    IDX_RIGHT_EYE_OUTER,
    head_pose_from_landmarks_px,
)


def _as_xy(pt: Any) -> Optional[tuple]:
    if not isinstance(pt, (list, tuple)) or len(pt) < 2:
        return None
    try:
        return float(pt[0]), float(pt[1])
    except (TypeError, ValueError):
        return None


def sightings_from_edge_payload(payload: Dict[str, Any]) -> List[FaceSighting]:
    """
    Expected payload::

        {
          "time_sec": float,
          "frame_width": int,
          "frame_height": int,
          "faces": [
            {
              "bbox": [x1,y1,x2,y2],
              "eyes_visible": bool,
              "face_width_px": float,
              "landmarks6": [[x,y], ...]  # nose,chin,Leye,Reye,Lmouth,Rmouth
              "quality_note": str | null
            }
          ]
        }
    """
    time_sec = float(payload.get("time_sec") or 0.0)
    w = int(payload.get("frame_width") or 0)
    h = int(payload.get("frame_height") or 0)
    faces = payload.get("faces") or []
    if not isinstance(faces, list) or w < 8 or h < 8:
        return []

    out: List[FaceSighting] = []
    need = max(IDX_2D) + 1
    for face in faces:
        if not isinstance(face, dict):
            continue
        bbox = face.get("bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
            continue
        try:
            box = (
                float(bbox[0]),
                float(bbox[1]),
                float(bbox[2]),
                float(bbox[3]),
            )
        except (TypeError, ValueError):
            continue
        eyes = bool(face.get("eyes_visible"))
        fw = float(face.get("face_width_px") or max(1.0, box[2] - box[0]))
        note = face.get("quality_note")
        if note is not None:
            note = str(note) or None
        yaw = pitch = None
        nose_xy = None
        pts6 = face.get("landmarks6")
        if eyes and isinstance(pts6, list) and len(pts6) >= 6 and w > 0 and h > 0:
            lm = np.zeros((need, 2), dtype=np.float64)
            mapped = [
                IDX_NOSE,
                IDX_CHIN,
                IDX_LEFT_EYE_OUTER,
                IDX_RIGHT_EYE_OUTER,
                IDX_MOUTH_LEFT,
                IDX_MOUTH_RIGHT,
            ]
            ok = True
            for i, idx in enumerate(mapped):
                xy = _as_xy(pts6[i])
                if xy is None:
                    ok = False
                    break
                lm[idx] = xy
            if ok:
                nose_xy = (float(lm[IDX_NOSE, 0]), float(lm[IDX_NOSE, 1]))
                pose = head_pose_from_landmarks_px(lm, w, h)
                if pose is not None:
                    yaw, pitch, _roll = pose
        # Client may also send yaw/pitch directly
        if yaw is None and face.get("yaw_deg") is not None:
            try:
                yaw = float(face["yaw_deg"])
                pitch = float(face.get("pitch_deg") or 0.0)
            except (TypeError, ValueError):
                pass
        out.append(
            FaceSighting(
                bbox_xyxy=box,
                eyes_visible=eyes,
                time_sec=time_sec,
                yaw_deg=yaw,
                pitch_deg=pitch,
                face_width_px=fw,
                quality_note=note,
                nose_xy=nose_xy,
            )
        )
    return out
