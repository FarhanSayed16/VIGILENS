"""
Multi-factor frame quality for orientation honesty.

Bad lighting, low contrast, or camera motion → unobservable sample.
Eyewear is a soft tip only — never excludes a registered face.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple

import cv2
import numpy as np

# Classroom-widened defaults (FaceHealth used tighter face-ROI bounds).
LUMA_MIN = 40.0
LUMA_MAX = 230.0
CONTRAST_MIN_STD = 15.0
STILLNESS_WINDOW_SEC = 1.0
STILLNESS_MIN_SAMPLES = 5
STILLNESS_MAX_MOTION_RATIO = 0.35
EYEWEAR_EDGE_THRESHOLD = 28
EYEWEAR_DENSITY_THRESHOLD = 0.22
EYEWEAR_VOTE_WINDOW = 15
EYEWEAR_CLEAR_MAJORITY = 0.55

IDX_NOSE = 1
IDX_NOSE_BRIDGE = 168


@dataclass
class FrameQuality:
    luma_ok: bool
    contrast_ok: bool
    stillness_ok: bool
    eyewear_clear: bool
    mean_luma: float
    contrast_std: float
    tip: Optional[str] = None

    @property
    def usable(self) -> bool:
        """Good enough for head-pose orientation (eyewear does not gate)."""
        return self.luma_ok and self.contrast_ok and self.stillness_ok

    def quality_note(self) -> Optional[str]:
        if not self.luma_ok:
            return "poor_lighting"
        if not self.contrast_ok:
            return "low_contrast"
        if not self.stillness_ok:
            return "camera_moving"
        return None

    def lecturer_tip(self) -> Optional[str]:
        tip = self.tip or self.quality_note()
        return {
            "too_dark": "Camera too dark — add light or face a brighter area.",
            "too_bright": "Camera too bright — reduce glare or move away from the window.",
            "poor_lighting": "Camera lighting is hard to measure — adjust light.",
            "low_contrast": "Image looks washed out — check focus and lighting.",
            "motion_blur": "Hold the camera still — motion makes faces hard to measure.",
            "camera_moving": "Hold the camera still — motion makes faces hard to measure.",
            "eyewear_detected": "Glasses may make the face harder to read.",
        }.get(tip or "", None)


def frame_luma(frame_bgr: np.ndarray) -> float:
    if frame_bgr is None or frame_bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    return float(np.mean(gray))


def face_contrast(face_crop_bgr: np.ndarray) -> float:
    if face_crop_bgr is None or face_crop_bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(face_crop_bgr, cv2.COLOR_BGR2GRAY)
    return float(np.std(gray))


class StillnessTracker:
    """Nose displacement over ~1 s. True = still enough for orientation."""

    def __init__(
        self,
        *,
        window_sec: float = STILLNESS_WINDOW_SEC,
        max_motion_ratio: float = STILLNESS_MAX_MOTION_RATIO,
        min_samples: int = STILLNESS_MIN_SAMPLES,
    ) -> None:
        self.window_sec = float(window_sec)
        self.max_motion_ratio = float(max_motion_ratio)
        self.min_samples = int(min_samples)
        self._history: List[Tuple[float, float, float]] = []

    def reset(self) -> None:
        self._history.clear()

    def update(
        self,
        time_sec: float,
        nose_x: float,
        nose_y: float,
        face_width: float,
    ) -> bool:
        self._history.append((time_sec, nose_x, nose_y))
        cutoff = time_sec - self.window_sec
        while self._history and self._history[0][0] < cutoff:
            self._history.pop(0)
        if len(self._history) < self.min_samples:
            return True
        total = 0.0
        for i in range(1, len(self._history)):
            dx = self._history[i][1] - self._history[i - 1][1]
            dy = self._history[i][2] - self._history[i - 1][2]
            total += math.hypot(dx, dy)
        if face_width < 1e-6:
            return True
        return (total / face_width) < self.max_motion_ratio


class EyewearDetector:
    """Soft tip only — majority vote that glasses may be present."""

    def __init__(self) -> None:
        self._votes: List[bool] = []

    def reset(self) -> None:
        self._votes.clear()

    def update(
        self,
        frame_bgr: np.ndarray,
        nose_bridge_px: Tuple[float, float],
    ) -> bool:
        h, w = frame_bgr.shape[:2]
        cx, cy = int(nose_bridge_px[0]), int(nose_bridge_px[1])
        hw = max(8, int(0.06 * w))
        hh = max(6, int(0.04 * h))
        x0, y0 = max(0, cx - hw), max(0, cy - hh)
        x1, y1 = min(w, cx + hw), min(h, cy + hh)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return True
        patch = frame_bgr[y0:y1, x0:x1]
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).astype(np.float32)
        edges = 0
        total = 0
        for row in range(gray.shape[0]):
            for col in range(gray.shape[1] - 1):
                if abs(float(gray[row, col] - gray[row, col + 1])) > EYEWEAR_EDGE_THRESHOLD:
                    edges += 1
                total += 1
        density = edges / max(total, 1)
        glasses_likely = density > EYEWEAR_DENSITY_THRESHOLD
        self._votes.append(not glasses_likely)
        if len(self._votes) > EYEWEAR_VOTE_WINDOW:
            self._votes.pop(0)
        clear_count = sum(self._votes)
        return clear_count >= len(self._votes) * EYEWEAR_CLEAR_MAJORITY


def assess_frame_quality(
    frame_bgr: np.ndarray,
    *,
    face_crop_bgr: Optional[np.ndarray] = None,
    nose_px: Optional[Tuple[float, float]] = None,
    nose_bridge_px: Optional[Tuple[float, float]] = None,
    face_width_px: float = 0.0,
    time_sec: float = 0.0,
    mean_luma: Optional[float] = None,
    luma_min: float = LUMA_MIN,
    luma_max: float = LUMA_MAX,
    contrast_min_std: float = CONTRAST_MIN_STD,
    stillness_tracker: Optional[StillnessTracker] = None,
    eyewear_detector: Optional[EyewearDetector] = None,
) -> FrameQuality:
    """Assess whether orientation from this face crop is trustworthy."""
    luma = float(mean_luma) if mean_luma is not None else frame_luma(frame_bgr)
    luma_ok = luma_min <= luma <= luma_max

    crop = face_crop_bgr if face_crop_bgr is not None else frame_bgr
    contrast = face_contrast(crop)
    contrast_ok = contrast >= contrast_min_std

    stillness_ok = True
    if stillness_tracker is not None and nose_px is not None:
        stillness_ok = stillness_tracker.update(
            time_sec, nose_px[0], nose_px[1], face_width_px
        )

    eyewear_clear = True
    if eyewear_detector is not None and nose_bridge_px is not None:
        eyewear_clear = eyewear_detector.update(frame_bgr, nose_bridge_px)

    tip = None
    if not luma_ok:
        tip = "too_dark" if luma < luma_min else "too_bright"
    elif not contrast_ok:
        tip = "low_contrast"
    elif not stillness_ok:
        tip = "motion_blur"
    elif not eyewear_clear:
        tip = "eyewear_detected"

    return FrameQuality(
        luma_ok=luma_ok,
        contrast_ok=contrast_ok,
        stillness_ok=stillness_ok,
        eyewear_clear=eyewear_clear,
        mean_luma=luma,
        contrast_std=contrast,
        tip=tip,
    )


def quality_thresholds_from_config(cfg: Optional[dict] = None) -> dict:
    q = (cfg or {}).get("quality") or {}
    return {
        "luma_min": float(q.get("luma_min", LUMA_MIN)),
        "luma_max": float(q.get("luma_max", LUMA_MAX)),
        "contrast_min_std": float(q.get("contrast_min_std", CONTRAST_MIN_STD)),
        "stillness_window_sec": float(q.get("stillness_window_sec", STILLNESS_WINDOW_SEC)),
        "stillness_max_ratio": float(q.get("stillness_max_ratio", STILLNESS_MAX_MOTION_RATIO)),
    }
