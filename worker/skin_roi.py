"""
Forehead skin ROI luma for lighting honesty.

Used only to judge whether a face is well lit — not for pulse or biometrics.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

import cv2
import numpy as np

# MediaPipe Face Mesh indices (FaceHealth roi.ts) — forehead only for lighting.
FOREHEAD_IDX = [
    10, 338, 297, 332, 333, 334, 296, 336, 9, 107, 66, 105, 104, 103, 67, 109
]
SKIN_LUMA_MIN = 70.0
SKIN_LUMA_MAX = 210.0
MIN_ROI_PIXELS = 50


def sample_roi_mean_bgr(
    frame_bgr: np.ndarray,
    lm_px: np.ndarray,
    region_indices: List[int],
) -> Optional[Tuple[float, float, float]]:
    """Mean BGR inside the convex hull of landmark indices."""
    if frame_bgr is None or frame_bgr.size == 0 or lm_px is None:
        return None
    h, w = frame_bgr.shape[:2]
    pts = []
    for idx in region_indices:
        if idx >= lm_px.shape[0]:
            return None
        pts.append([int(lm_px[idx, 0]), int(lm_px[idx, 1])])
    if len(pts) < 3:
        return None
    hull = cv2.convexHull(np.array(pts, dtype=np.int32))
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillConvexPoly(mask, hull, 255)
    pixels = frame_bgr[mask > 0]
    if pixels.shape[0] < MIN_ROI_PIXELS:
        return None
    mean_bgr = pixels.mean(axis=0)
    return float(mean_bgr[0]), float(mean_bgr[1]), float(mean_bgr[2])


def forehead_luma(frame_bgr: np.ndarray, lm_px: np.ndarray) -> Optional[float]:
    """Mean forehead luma 0–255, or None if the ROI is too small."""
    bgr = sample_roi_mean_bgr(frame_bgr, lm_px, FOREHEAD_IDX)
    if bgr is None:
        return None
    b, g, r = bgr
    return float(0.2126 * r + 0.7152 * g + 0.0722 * b)


def skin_luma_ok(
    frame_bgr: np.ndarray,
    lm_px: np.ndarray,
    *,
    luma_min: float = SKIN_LUMA_MIN,
    luma_max: float = SKIN_LUMA_MAX,
) -> Tuple[bool, Optional[float]]:
    """(ok, luma). If ROI missing, do not block (ok=True, luma=None)."""
    luma = forehead_luma(frame_bgr, lm_px)
    if luma is None:
        return True, None
    return luma_min <= luma <= luma_max, luma
