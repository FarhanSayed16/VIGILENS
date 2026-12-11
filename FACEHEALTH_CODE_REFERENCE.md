# FaceHealth → VIGILENS: Code Reference & Implementation Cookbook

> **Purpose**: This document is the **standalone code reference** companion to `VIGILENS_ENHANCEMENT_PLAN.md`. It contains every algorithm, formula, threshold, landmark index, and implementation pattern extracted from the FaceHealth AI codebase — so VIGILENS can implement every enhancement **without** needing access to the FaceHealth repo.

> [!IMPORTANT]
> This document is **self-contained**. All logic below was extracted from `face-health-ai/web/lib/quality.ts`, `face-health-ai/web/lib/rppg.ts`, and `face-health-ai/web/lib/roi.ts`. Every code block is either verbatim-translated Python or pseudo-code with exact constants.

---

## Table of Contents

1. [MediaPipe Landmark Map (Shared Between Both Projects)](#1-mediapipe-landmark-map)
2. [Enhancement 1 — Frame Quality Gating](#2-enhancement-1--frame-quality-gating)
3. [Enhancement 2 — EAR Drowsiness Detection](#3-enhancement-2--ear-drowsiness-detection)
4. [Enhancement 3 — Uniform Resampling](#4-enhancement-3--uniform-resampling)
5. [Enhancement 4 — Confidence Scoring](#5-enhancement-4--confidence-scoring)
6. [Enhancement 5 — Edge Landmarking (Bandwidth Reduction)](#6-enhancement-5--edge-landmarking)
7. [Enhancement 6 — Skin ROI Luma (Lighting-Adaptive Thresholds)](#7-enhancement-6--skin-roi-luma)
8. [Enhancement 7 — Decline Interpolation](#8-enhancement-7--decline-interpolation)
9. [Enhancement 8 — rPPG Arousal Proxy](#9-enhancement-8--rppg-arousal-proxy)
10. [Enhancement 9 — EQI Composite Metric](#10-enhancement-9--eqi-composite-metric)
11. [Config Additions](#11-config-additions)
12. [File Change Summary](#12-file-change-summary)

---

## 1. MediaPipe Landmark Map

Both FaceHealth and VIGILENS use the **same 478-point MediaPipe Face Landmarker** model (same `.task` bundle, same download URL). Landmark indices are directly compatible.

### Landmarks Already Used by VIGILENS

```python
# From VIGILENS/worker/vision_mediapipe.py
IDX_NOSE = 1
IDX_CHIN = 152
IDX_LEFT_EYE_OUTER = 33
IDX_RIGHT_EYE_OUTER = 263
IDX_MOUTH_LEFT = 61
IDX_MOUTH_RIGHT = 291
```

### Landmarks Used by FaceHealth (New to VIGILENS)

```python
# Skin ROI regions — forehead + bilateral cheeks
# From face-health-ai/web/lib/roi.ts
ROI_REGIONS = {
    "forehead": [10, 338, 297, 332, 333, 334, 296, 336, 9, 107, 66, 105, 104, 103, 67, 109],
    "left_malar": [116, 117, 118, 119, 120, 100, 142, 203, 205, 50, 187, 147, 123],
    "right_malar": [345, 346, 347, 348, 349, 329, 371, 423, 425, 280, 411, 376, 352],
}

# Nose bridge (eyewear detection)
# Landmarks 168 (primary), 6 (fallback), 197 (area)
IDX_NOSE_BRIDGE = 168
IDX_NOSE_BRIDGE_FALLBACK = 6

# EAR (Eye Aspect Ratio) — VIGILENS needs to add these
# Standard MediaPipe FaceMesh vertical/horizontal landmarks:
# Left eye
IDX_LEFT_EYE_TOP = 159       # upper lid midpoint
IDX_LEFT_EYE_BOTTOM = 145    # lower lid midpoint
IDX_LEFT_EYE_INNER = 133     # inner corner
IDX_LEFT_EYE_OUTER = 33      # outer corner (already in VIGILENS)
# Right eye
IDX_RIGHT_EYE_TOP = 386      # upper lid midpoint
IDX_RIGHT_EYE_BOTTOM = 374   # lower lid midpoint
IDX_RIGHT_EYE_INNER = 362    # inner corner
IDX_RIGHT_EYE_OUTER = 263    # outer corner (already in VIGILENS)
```

---

## 2. Enhancement 1 — Frame Quality Gating

### Problem in VIGILENS Today

VIGILENS only checks `frame_mean_luma(frame) < 8.0` (almost pure black). It accepts dark, blurry, overexposed, and moving frames as valid data.

**Current gate** (from `VIGILENS/worker/capture.py:104`):
```python
if luma < 8.0:
    continue  # skip black/locked frames
```

### FaceHealth Quality Logic (Complete)

FaceHealth gates on **6 factors**. Below is the full logic translated to Python for VIGILENS:

```python
# File: worker/frame_quality.py (NEW)

from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional, Tuple
import numpy as np
import cv2
import math


@dataclass
class FrameQuality:
    """Per-frame quality assessment — mirrors FaceHealth's 6-factor gate."""
    luma_ok: bool           # brightness in usable range
    contrast_ok: bool       # enough dynamic range
    stillness_ok: bool      # face not moving too fast
    eyewear_clear: bool     # no glasses detected (confidence vote)
    mean_luma: float        # 0-255
    contrast_std: float     # stddev of face ROI
    tip: Optional[str] = None

    @property
    def usable(self) -> bool:
        """Frame good enough for Tier-2 head pose to be reliable."""
        return self.luma_ok and self.contrast_ok and self.stillness_ok

    @property
    def score(self) -> float:
        """0.0–1.0 composite quality for weighting."""
        factors = [self.luma_ok, self.contrast_ok, self.stillness_ok, self.eyewear_clear]
        return sum(factors) / len(factors)


# ── Luma Check ──────────────────────────────────────────
# FaceHealth thresholds (quality.ts:131-134):
#   lighting = L >= 70 && L <= 210
#   where L = 0.2126*R + 0.7152*G + 0.0722*B
#
# For VIGILENS (BGR OpenCV), use grayscale mean:
LUMA_MIN = 40    # FaceHealth uses 70 on face ROI; VIGILENS sees full frame, lower OK
LUMA_MAX = 230   # FaceHealth uses 210; slightly wider for classroom overhead lighting


def _frame_luma(frame_bgr: np.ndarray) -> float:
    """Mean brightness of full frame (0-255)."""
    if frame_bgr is None or frame_bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    return float(np.mean(gray))


# ── Contrast Check ──────────────────────────────────────
# FaceHealth doesn't have an explicit contrast check, but its skin-tone
# validation implicitly catches low-contrast frames. For VIGILENS we
# add a simple stddev check on the face crop.
CONTRAST_MIN_STD = 15.0  # stddev < 15 on face crop = washed out or fog


def _face_contrast(face_crop_bgr: np.ndarray) -> float:
    """Stddev of face crop luminance."""
    if face_crop_bgr is None or face_crop_bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(face_crop_bgr, cv2.COLOR_BGR2GRAY)
    return float(np.std(gray))


# ── Stillness Check ─────────────────────────────────────
# FaceHealth tracks nose landmark (index 1) position over 1 second.
# If cumulative displacement / face_width > 0.35 → not still.
#
# From quality.ts:112-123:
#   nose = landmarks[1]
#   noseHistory.push({ t: now, x: nose.x, y: nose.y })
#   while (noseHistory.length && now - noseHistory[0].t > 1000) noseHistory.shift()
#   if (noseHistory.length >= 5):
#       dist = sum(hypot(dx, dy) for consecutive pairs)
#       stillness = dist / box.w < 0.35
STILLNESS_WINDOW_SEC = 1.0
STILLNESS_MIN_SAMPLES = 5
STILLNESS_MAX_MOTION_RATIO = 0.35  # displacement / face_width


class StillnessTracker:
    """Track nose landmark displacement over a 1-second sliding window."""

    def __init__(self):
        self._history: List[Tuple[float, float, float]] = []  # (time, x, y)

    def reset(self):
        self._history.clear()

    def update(self, time_sec: float, nose_x: float, nose_y: float, face_width: float) -> bool:
        """Returns True if face is still enough."""
        self._history.append((time_sec, nose_x, nose_y))
        # Trim to 1-second window
        cutoff = time_sec - STILLNESS_WINDOW_SEC
        while self._history and self._history[0][0] < cutoff:
            self._history.pop(0)
        if len(self._history) < STILLNESS_MIN_SAMPLES:
            return True  # not enough data, assume still
        total_dist = 0.0
        for i in range(1, len(self._history)):
            dx = self._history[i][1] - self._history[i - 1][1]
            dy = self._history[i][2] - self._history[i - 1][2]
            total_dist += math.hypot(dx, dy)
        if face_width < 1e-6:
            return True
        return (total_dist / face_width) < STILLNESS_MAX_MOTION_RATIO


# ── Eyewear Detection ──────────────────────────────────
# FaceHealth uses an edge-density heuristic on the nose-bridge patch.
# From quality.ts:53-90:
#   - Sample a patch around landmark 168 (nose bridge between eyes)
#   - Patch size: 6% of frame width × 4% of frame height
#   - Compute horizontal gradient: |luma(pixel) - luma(pixel+1)| > 28
#   - If edge_density > 0.22 → glasses likely
#   - Voting: accumulate 15 frames, majority (55%) wins
#
# For VIGILENS (OpenCV, not Canvas API):
EYEWEAR_EDGE_THRESHOLD = 28       # gradient threshold per pixel
EYEWEAR_DENSITY_THRESHOLD = 0.22  # edge pixels / total pixels
EYEWEAR_VOTE_WINDOW = 15          # frames to accumulate
EYEWEAR_CLEAR_MAJORITY = 0.55     # fraction of "no glasses" votes to pass


class EyewearDetector:
    """Edge-density heuristic for glasses detection (ported from FaceHealth)."""

    def __init__(self):
        self._votes: List[bool] = []  # True = clear (no glasses)

    def reset(self):
        self._votes.clear()

    def update(self, frame_bgr: np.ndarray, nose_bridge_px: Tuple[float, float]) -> bool:
        """Returns True if no glasses detected (majority vote)."""
        h, w = frame_bgr.shape[:2]
        cx, cy = int(nose_bridge_px[0]), int(nose_bridge_px[1])
        # Patch dimensions from FaceHealth
        hw = max(8, int(0.06 * w))
        hh = max(6, int(0.04 * h))
        x0 = max(0, cx - hw)
        y0 = max(0, cy - hh)
        x1 = min(w, cx + hw)
        y1 = min(h, cy + hh)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return True  # patch too small, skip

        patch = frame_bgr[y0:y1, x0:x1]
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).astype(np.float32)
        # Horizontal gradient
        edges = 0
        total = 0
        for row in range(gray.shape[0]):
            for col in range(gray.shape[1] - 1):
                if abs(gray[row, col] - gray[row, col + 1]) > EYEWEAR_EDGE_THRESHOLD:
                    edges += 1
                total += 1
        density = edges / max(total, 1)
        glasses_likely = density > EYEWEAR_DENSITY_THRESHOLD

        self._votes.append(not glasses_likely)
        if len(self._votes) > EYEWEAR_VOTE_WINDOW:
            self._votes.pop(0)
        clear_count = sum(self._votes)
        return clear_count >= len(self._votes) * EYEWEAR_CLEAR_MAJORITY


# ── Combined Quality Assessor ──────────────────────────
def assess_frame_quality(
    frame_bgr: np.ndarray,
    *,
    face_crop_bgr: Optional[np.ndarray] = None,
    nose_px: Optional[Tuple[float, float]] = None,
    nose_bridge_px: Optional[Tuple[float, float]] = None,
    face_width_px: float = 0.0,
    time_sec: float = 0.0,
    stillness_tracker: Optional[StillnessTracker] = None,
    eyewear_detector: Optional[EyewearDetector] = None,
) -> FrameQuality:
    """Assess frame quality using FaceHealth-derived checks."""
    mean_luma = _frame_luma(frame_bgr)
    luma_ok = LUMA_MIN <= mean_luma <= LUMA_MAX

    crop = face_crop_bgr if face_crop_bgr is not None else frame_bgr
    contrast = _face_contrast(crop)
    contrast_ok = contrast >= CONTRAST_MIN_STD

    stillness_ok = True
    if stillness_tracker is not None and nose_px is not None:
        stillness_ok = stillness_tracker.update(time_sec, nose_px[0], nose_px[1], face_width_px)

    eyewear_clear = True
    if eyewear_detector is not None and nose_bridge_px is not None:
        eyewear_clear = eyewear_detector.update(frame_bgr, nose_bridge_px)

    tip = None
    if not luma_ok:
        tip = "too_dark" if mean_luma < LUMA_MIN else "too_bright"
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
        mean_luma=mean_luma,
        contrast_std=contrast,
        tip=tip,
    )
```

### Integration Point in VIGILENS

In `worker/features.py`, function `fuse_seat_feature()` — after getting the face crop and before running `estimate_head_pose()`:

```python
# In fuse_seat_feature(), after line 199 (crop, _offset = _person_face_crop(frame_bgr, person))
quality = assess_frame_quality(
    frame_bgr,
    face_crop_bgr=crop,
    nose_px=...,            # from landmarks if available
    nose_bridge_px=...,     # landmark 168 if available
    face_width_px=...,      # from prior detection
    time_sec=time_sec,
    stillness_tracker=_seat_stillness.get(seat_id),
    eyewear_detector=_seat_eyewear.get(seat_id),
)
if not quality.usable:
    feat.data_quality_note = quality.tip
    # Still return Tier-1 body proxy as fallback
```

Add `frame_quality_score: Optional[float] = None` field to `SeatFrameFeature`.

---

## 3. Enhancement 2 — EAR Drowsiness Detection

### The EAR Formula

The Eye Aspect Ratio (EAR) measures eye openness. When EAR drops below a threshold persistently, the person is drowsy or sleeping.

```
EAR = (|P2 - P6| + |P3 - P5|) / (2 × |P1 - P4|)

Where for MediaPipe FaceMesh:
  Left eye:  P1=33(outer), P2=159(top), P3=145(bottom), P4=133(inner)
  Right eye: P1=263(outer), P2=386(top), P3=374(bottom), P4=362(inner)
```

### Complete Python Implementation

```python
# File: worker/ear_tracker.py (NEW)

from __future__ import annotations
from collections import deque
from dataclasses import dataclass
from typing import Deque, Optional, Tuple
import math
import numpy as np


# MediaPipe FaceMesh landmark indices for EAR
# Left eye
_L_OUTER = 33
_L_TOP = 159
_L_BOTTOM = 145
_L_INNER = 133
# Right eye
_R_OUTER = 263
_R_TOP = 386
_R_BOTTOM = 374
_R_INNER = 362

# Thresholds — tuned from literature (Soukupová & Čech 2016, adapted for 478-pt mesh)
EAR_DROWSY_THRESHOLD = 0.21     # below this = eye closed/nearly closed
EAR_BLINK_THRESHOLD = 0.19      # below this = definite blink
DROWSY_CONSECUTIVE_SEC = 2.0    # closed > 2s = drowsy cue
BLINK_MAX_DURATION_SEC = 0.4    # normal blink < 400ms


@dataclass
class EARResult:
    ear_left: float
    ear_right: float
    ear_avg: float
    blink_closed: bool      # eyes closed this frame (ear < blink threshold)
    drowsy_cue: bool        # eyes closed for > DROWSY_CONSECUTIVE_SEC


def _distance(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
    return math.hypot(p2[0] - p1[0], p2[1] - p1[1])


def compute_ear(lm_px: np.ndarray) -> Optional[Tuple[float, float]]:
    """
    Compute EAR for both eyes from (N, 2) pixel landmark array.
    Returns (ear_left, ear_right) or None if landmarks missing.

    Formula: EAR = (|top - bottom|) / (|outer - inner|)
    Simplified single-vertical variant (MediaPipe has only 1 clear pair per lid).
    """
    if lm_px.shape[0] < max(_R_TOP, _R_BOTTOM, _R_INNER) + 1:
        return None

    # Left eye
    l_vert = _distance(tuple(lm_px[_L_TOP]), tuple(lm_px[_L_BOTTOM]))
    l_horiz = _distance(tuple(lm_px[_L_OUTER]), tuple(lm_px[_L_INNER]))
    ear_l = l_vert / max(l_horiz, 1e-6)

    # Right eye
    r_vert = _distance(tuple(lm_px[_R_TOP]), tuple(lm_px[_R_BOTTOM]))
    r_horiz = _distance(tuple(lm_px[_R_OUTER]), tuple(lm_px[_R_INNER]))
    ear_r = r_vert / max(r_horiz, 1e-6)

    return ear_l, ear_r


class EARTracker:
    """
    Per-seat EAR tracker with drowsiness detection.
    Call update() per frame; it returns EARResult with drowsy_cue.
    """

    def __init__(self, *, sample_interval_sec: float = 0.4):
        self._closed_start: Optional[float] = None
        self._sample_interval = sample_interval_sec

    def reset(self):
        self._closed_start = None

    def update(self, lm_px: np.ndarray, time_sec: float) -> Optional[EARResult]:
        """Compute EAR and update drowsy tracking. Returns None if landmarks insufficient."""
        ears = compute_ear(lm_px)
        if ears is None:
            return None
        ear_l, ear_r = ears
        ear_avg = (ear_l + ear_r) / 2.0
        blink_closed = ear_avg < EAR_BLINK_THRESHOLD
        # Track consecutive closure
        if ear_avg < EAR_DROWSY_THRESHOLD:
            if self._closed_start is None:
                self._closed_start = time_sec
        else:
            self._closed_start = None
        drowsy_cue = False
        if self._closed_start is not None:
            duration = time_sec - self._closed_start
            drowsy_cue = duration >= DROWSY_CONSECUTIVE_SEC
        return EARResult(
            ear_left=ear_l,
            ear_right=ear_r,
            ear_avg=ear_avg,
            blink_closed=blink_closed,
            drowsy_cue=drowsy_cue,
        )
```

### Integration in VIGILENS

1. **Add fields to `SeatFrameFeature`** (in `worker/features.py`):
   ```python
   ear_avg: Optional[float] = None
   blink_closed: bool = False
   drowsy_cue: bool = False
   ```

2. **Add state label** (in `worker/features.py`):
   ```python
   STATE_DROWSY_CUE = "drowsy_cue"
   ```

3. **Call in `fuse_seat_feature()`** after `estimate_head_pose()`:
   ```python
   # After getting head pose (line ~209), if we have landmarks:
   if head is not None and lm_px is not None:
       ear_result = ear_tracker.update(lm_px, time_sec)
       if ear_result is not None:
           feat.ear_avg = ear_result.ear_avg
           feat.blink_closed = ear_result.blink_closed
           feat.drowsy_cue = ear_result.drowsy_cue
   ```

4. **Add to `observation_state()`** — drowsy_cue as a new state between head_down and not_target_oriented:
   ```python
   if self.drowsy_cue:
       return STATE_DROWSY_CUE
   ```

5. **Add `drowsy_cue_pct` to aggregation** (in `worker/aggregation.py`):
   ```python
   # In the seat loop, count drowsy cues:
   drowsy_count = sum(1 for s in observable if s.drowsy_cue)
   # After seat loop:
   drowsy_pct = round(100.0 * drowsy_sustained / n_usable, 1) if n_usable else 0.0
   # Add to window dict:
   "drowsy_cue_pct": drowsy_pct,
   ```

---

## 4. Enhancement 3 — Uniform Resampling

### Problem

VIGILENS samples at ~2.5 FPS target but actual intervals vary (phone JPEG push has jitter, webcam grabs are non-uniform). The aggregation counts samples equally — a burst of 5 frames in 0.2s counts 5× more than 1 frame in 2s.

### FaceHealth's Resampling Logic

FaceHealth resamples all RGB traces to a uniform 30 FPS grid with linear interpolation before any analysis.

**From `rppg.ts:328-346`** — translated to Python:

```python
# File: Add to worker/aggregation.py

def resample_features(
    features: List[SeatFrameFeature],
    target_interval_sec: float,
) -> List[SeatFrameFeature]:
    """
    Resample per-seat features to a uniform time grid via nearest-neighbor.

    FaceHealth uses linear interpolation on continuous RGB signals.
    For VIGILENS, features are discrete labels (oriented/not/unobservable),
    so we use nearest-neighbor: at each grid point, pick the closest sample.

    This eliminates burst-weighting bias in aggregation.
    """
    if not features or target_interval_sec <= 0:
        return features

    # Group by seat
    from collections import defaultdict
    by_seat: dict[str, list[SeatFrameFeature]] = defaultdict(list)
    for f in features:
        by_seat[f.seat_id].append(f)

    t_min = min(f.time_sec for f in features)
    t_max = max(f.time_sec for f in features)
    if t_max - t_min < target_interval_sec:
        return features

    # Build uniform grid
    grid_times = []
    t = t_min
    while t <= t_max:
        grid_times.append(round(t, 6))
        t += target_interval_sec

    resampled: List[SeatFrameFeature] = []
    for seat_id, seat_feats in by_seat.items():
        seat_feats.sort(key=lambda f: f.time_sec)
        times = [f.time_sec for f in seat_feats]
        for gt in grid_times:
            # Nearest neighbor
            best_idx = 0
            best_dist = abs(times[0] - gt)
            for i, t in enumerate(times):
                d = abs(t - gt)
                if d < best_dist:
                    best_dist = d
                    best_idx = i
            if best_dist > target_interval_sec * 1.5:
                continue  # gap too large, skip
            # Clone with new timestamp
            src = seat_feats[best_idx]
            clone = SeatFrameFeature(
                seat_id=src.seat_id,
                time_sec=gt,
                occupied=src.occupied,
                target_oriented=src.target_oriented,
                yaw_prime_deg=src.yaw_prime_deg,
                pitch_deg=src.pitch_deg,
                head_down_cue=src.head_down_cue,
                hand_raised=src.hand_raised,
                tier=src.tier,
                data_quality_note=src.data_quality_note,
                person_conf=src.person_conf,
                face_width_px=src.face_width_px,
            )
            resampled.append(clone)
    return resampled
```

### Integration

Call `resample_features()` at the **top of `aggregate_windows()`**, before bucketing:

```python
def aggregate_windows(features, *, expected_seat_ids, ...):
    # NEW: uniform resampling before bucketing
    sample_interval = sample_interval_sec or (1.0 / 2.5)  # from config
    features = resample_features(list(features), sample_interval)
    # ... rest of function unchanged
```

---

## 5. Enhancement 4 — Confidence Scoring

### FaceHealth's Confidence Formula

FaceHealth scores confidence as a **weighted sum of 5 factors**. We adapt this for VIGILENS per-window output.

**From `rppg.ts:409-433`**:

```python
# Weights (sum to 1.0):
#   0.35 × signal_quality   (SQI in FH → observation_fraction in VIGILENS)
#   0.25 × agreement        (sliding HR consistency → yaw consistency across seats)
#   0.20 × peak_ratio       (spectral peak clarity → dominant_cue clarity)
#   0.10 × fps_factor       (actual FPS / target FPS → temporal_coverage)
#   0.10 × face_fraction    (face visible fraction → Tier-2 fraction)

def window_confidence(
    n_usable: int,
    n_expected: int,
    tier2_fraction: float,          # fraction of samples that were Tier-2 (not Tier-1)
    observation_fraction: float,    # fraction of samples that were observable
    yaw_stddev_deg: float,          # stddev of yaw across usable seats
    dominant_cue_ratio: float,      # fraction of samples in dominant_cue category
    actual_fps: float,
    target_fps: float,
) -> dict:
    """
    Per-window confidence score (0-100) and label.

    Adapted from FaceHealth rppg.ts:scoreConfidence.
    """
    # Factor 1: Coverage as fraction (like faceFrac)
    coverage_factor = min(1.0, n_usable / max(n_expected, 1))

    # Factor 2: Yaw agreement (lower stddev = more consistent = higher agreement)
    # FaceHealth: agreement = max(0, 1 - spread / 15)
    agreement = max(0.0, 1.0 - yaw_stddev_deg / 30.0)

    # Factor 3: Observation rate (like SQI — fraction of actually usable data)
    obs_factor = min(1.0, observation_fraction)

    # Factor 4: Temporal coverage (actual vs target FPS)
    fps_factor = min(1.0, actual_fps / max(target_fps, 0.1))

    # Factor 5: Tier-2 rate (head pose more reliable than shoulder proxy)
    tier2_factor = min(1.0, tier2_fraction)

    raw = (
        0.30 * obs_factor
        + 0.25 * agreement
        + 0.20 * coverage_factor
        + 0.15 * tier2_factor
        + 0.10 * fps_factor
    )
    score = round(min(100, max(0, raw * 100)))

    # Labels — same thresholds as FaceHealth
    if score >= 70:
        label = "high"
    elif score >= 45:
        label = "medium"
    else:
        label = "low"

    return {
        "confidence": score,
        "confidence_label": label,
    }
```

### Integration

Add to each window dict in `aggregate_windows()` output:

```python
conf = window_confidence(
    n_usable=n_usable,
    n_expected=expected_n,
    tier2_fraction=tier2_count / max(total_observable, 1),
    observation_fraction=total_observable / max(total_samples, 1),
    yaw_stddev_deg=np.std(all_yaws) if all_yaws else 45.0,
    dominant_cue_ratio=max(dominant_counts.values()) / max(sum(dominant_counts.values()), 1),
    actual_fps=actual_sample_count / max(usable_span_sec, 0.1),
    target_fps=1.0 / sample_interval_sec,
)
# Add to window dict:
"confidence": conf["confidence"],
"confidence_label": conf["confidence_label"],
```

---

## 6. Enhancement 5 — Edge Landmarking

> [!NOTE]
> This is a **frontend change** (React/TypeScript) + a new backend route. The logic is from FaceHealth's browser-side MediaPipe usage.

### Concept

Currently VIGILENS sends full JPEG frames (~80-120 KB each at 12 FPS) from phone to backend. With edge landmarking, the phone runs MediaPipe Face Landmarker in the browser (WASM), extracts just the 478 landmarks, and sends only the landmark JSON (~0.5-2 KB).

### Key Parameters from FaceHealth

```typescript
// From face-health-ai/web/app/scan/ScanClient.tsx (MediaPipe WASM setup):
// FaceHealth loads the same model in the browser:
const FACE_LANDMARKER_WASM_URL = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@latest/wasm";
const FACE_LANDMARKER_MODEL_URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task";

// MediaPipe initialization pattern (TypeScript for VIGILENS frontend):
import { FaceLandmarker, FilesetResolver } from "@mediapipe/tasks-vision";

async function createEdgeLandmarker(): Promise<FaceLandmarker> {
    const vision = await FilesetResolver.forVisionTasks(FACE_LANDMARKER_WASM_URL);
    return FaceLandmarker.createFromOptions(vision, {
        baseOptions: {
            modelAssetPath: FACE_LANDMARKER_MODEL_URL,
            delegate: "GPU",  // WebGL acceleration
        },
        runningMode: "VIDEO",
        numFaces: 5,  // VIGILENS needs multi-face; FaceHealth uses 1
        outputFacialTransformationMatrixes: false,
    });
}
```

### Data Size Comparison

| Mode | Per-frame | At 12 FPS | At 2.5 FPS |
|------|-----------|-----------|------------|
| **Current (JPEG)** | 80-120 KB | 60-86 MB/min | 12-18 MB/min |
| **Edge landmarks (JSON)** | 0.5-2 KB | 0.4-1.4 MB/min | 0.08-0.3 MB/min |
| **Savings** | **98-99%** | **98-99%** | **98-99%** |

### Backend Route

```python
# File: Add to backend API (FastAPI route)
# New endpoint: POST /api/sessions/{session_id}/landmarks
# Payload: { "time_sec": float, "faces": [ { "landmarks": [[x,y], ...] } ] }

@router.post("/api/sessions/{session_id}/landmarks")
async def push_landmarks(session_id: str, payload: LandmarkPushPayload):
    """Accept pre-computed landmarks from edge (phone browser) instead of JPEG frames."""
    for face in payload.faces:
        lm_px = np.array(face.landmarks, dtype=np.float64)  # (478, 2) or (N, 2)
        # Run solvePnP directly — skip JPEG decode + MediaPipe detection
        pose = head_pose_from_landmarks_px(lm_px, face.frame_width, face.frame_height)
        # ... feed into feature extraction pipeline
```

---

## 7. Enhancement 6 — Skin ROI Luma

### Concept

Instead of using full-frame brightness to judge lighting, extract mean luma from the **forehead** skin ROI (same 3-region ROI FaceHealth uses for rPPG). This gives a per-face lighting quality signal.

### ROI Sampling Logic (from FaceHealth)

```python
# File: worker/skin_roi.py (NEW)

import numpy as np
import cv2
from typing import Dict, List, Optional, Tuple

# MediaPipe landmark indices for skin ROI regions
# From face-health-ai/web/lib/roi.ts
ROI_REGIONS = {
    "forehead": [10, 338, 297, 332, 333, 334, 296, 336, 9, 107, 66, 105, 104, 103, 67, 109],
    "left_malar": [116, 117, 118, 119, 120, 100, 142, 203, 205, 50, 187, 147, 123],
    "right_malar": [345, 346, 347, 348, 349, 329, 371, 423, 425, 280, 411, 376, 352],
}

# FaceHealth quality thresholds for skin ROI
# From quality.ts:131-132: lighting = L >= 70 && L <= 210
SKIN_LUMA_MIN = 70
SKIN_LUMA_MAX = 210


def sample_roi_mean_bgr(
    frame_bgr: np.ndarray,
    lm_px: np.ndarray,
    region_indices: List[int],
) -> Optional[Tuple[float, float, float]]:
    """
    Mean BGR of pixels inside the convex hull of given landmark indices.

    Ported from face-health-ai/web/lib/roi.ts:sampleRoiRgb.
    Uses OpenCV fillConvexPoly for efficiency (no Canvas API needed).
    """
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
    if pixels.shape[0] < 50:  # FaceHealth minimum: 50 pixels
        return None

    mean_bgr = pixels.mean(axis=0)
    return float(mean_bgr[0]), float(mean_bgr[1]), float(mean_bgr[2])


def forehead_luma(frame_bgr: np.ndarray, lm_px: np.ndarray) -> Optional[float]:
    """
    Mean luma of forehead ROI.
    Returns 0-255 float, or None if forehead not visible enough.
    """
    bgr = sample_roi_mean_bgr(frame_bgr, lm_px, ROI_REGIONS["forehead"])
    if bgr is None:
        return None
    b, g, r = bgr
    # ITU-R BT.709 luma (same as FaceHealth quality.ts:25-27)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def skin_luma_ok(frame_bgr: np.ndarray, lm_px: np.ndarray) -> Tuple[bool, Optional[float]]:
    """Check if forehead ROI luma is in usable range. Returns (ok, luma_value)."""
    luma = forehead_luma(frame_bgr, lm_px)
    if luma is None:
        return True, None  # can't check, don't block
    return SKIN_LUMA_MIN <= luma <= SKIN_LUMA_MAX, luma
```

### FaceHealth Skin-Tone Validation (Bonus)

FaceHealth also validates that the ROI is actually skin using **YCbCr chrominance bounds**:

```python
# From quality.ts:140-148
# YCbCr conversion + skin-tone check
def is_skin_tone(r: float, g: float, b: float) -> bool:
    """
    Check if RGB is in skin chrominance range (YCbCr space).
    Thresholds from FaceHealth quality.ts.
    """
    y  = 0.299 * r + 0.587 * g + 0.114 * b
    cb = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b
    return y > 40 and 77 <= cb <= 127 and 133 <= cr <= 173
```

> [!TIP]
> For VIGILENS: use `forehead_luma()` to decide whether to trust the frame, and `is_skin_tone()` as an additional face-validity check (confirms the face crop actually contains a face, not a hand or paper).

---

## 8. Enhancement 7 — Decline Interpolation

### Problem

VIGILENS detects engagement decline via rolling-median smoothing (in `worker/drop_events.py`). But when TTOI is `None` (insufficient coverage), the decline detector sees a gap and may false-trigger when data resumes.

### Logic (Derived from FaceHealth's Approach)

FaceHealth interpolates over short gaps in its rPPG signal (the `resampleRgb` function). We adapt this for TTOI:

```python
# File: Add to worker/drop_events.py

def interpolate_ttoi_gaps(
    windows: List[dict],
    max_gap_windows: int = 2,
) -> List[dict]:
    """
    Fill short TTOI gaps (None values) with linear interpolation.

    FaceHealth interpolates RGB signal gaps up to 1.6s (~48 frames at 30fps).
    For VIGILENS at 30s windows, we interpolate gaps up to 2 windows (60s).

    This prevents false decline triggers when coverage briefly drops
    (e.g., camera briefly blocked, then unblocked).
    """
    ttoi_values = [w.get("ttoi") for w in windows]
    result = list(windows)  # shallow copy

    for i, val in enumerate(ttoi_values):
        if val is not None:
            continue
        # Find nearest non-None before and after
        before_i = None
        for j in range(i - 1, -1, -1):
            if ttoi_values[j] is not None:
                before_i = j
                break
        after_i = None
        for j in range(i + 1, len(ttoi_values)):
            if ttoi_values[j] is not None:
                after_i = j
                break
        # Only interpolate if gap is small enough and we have both endpoints
        if before_i is None or after_i is None:
            continue
        gap = after_i - before_i - 1
        if gap > max_gap_windows:
            continue
        # Linear interpolation
        before_val = ttoi_values[before_i]
        after_val = ttoi_values[after_i]
        frac = (i - before_i) / (after_i - before_i)
        interpolated = before_val + frac * (after_val - before_val)
        result[i] = dict(result[i])  # copy
        result[i]["ttoi"] = round(interpolated, 1)
        result[i]["data_quality_note"] = "interpolated"
    return result
```

---

## 9. Enhancement 8 — rPPG Arousal Proxy

> [!WARNING]
> This is the most complex enhancement. It ports FaceHealth's rPPG pipeline to Python for class-level arousal estimation. Only proceed after Enhancements 1-7 are stable. The signal is experimental and must be labelled as such.

### Core rPPG Algorithms (Python Translation)

FaceHealth uses three rPPG methods and picks the best by SQI. Below are the key algorithms:

#### POS (Plane-Orthogonal-to-Skin) Method

```python
# From rppg.ts:28-53 — POS algorithm
import numpy as np

def pos_window(rgb: np.ndarray) -> np.ndarray:
    """
    POS rPPG on a single window of RGB samples.
    rgb: (N, 3) array of mean RGB values per frame.
    Returns: (N,) pulse signal.
    """
    n = rgb.shape[0]
    mu = rgb.mean(axis=0)
    mu = np.where(np.abs(mu) < 1e-8, 1e-8, mu)
    cn = rgb / mu - 1  # colour-normalized
    s1 = cn[:, 1] - cn[:, 2]       # G - B
    s2 = cn[:, 1] + cn[:, 2] - 2 * cn[:, 0]  # G + B - 2R
    alpha = np.std(s1) / (np.std(s2) + 1e-8)
    h = s1 + alpha * s2
    return h - h.mean()
```

#### Bandpass Filter (Butterworth, Zero-Phase)

```python
# From rppg.ts:124-174 — Cascaded 2nd-order Butterworth, zero-phase
def bandpass_butter(x: np.ndarray, fs: float, lo: float, hi: float) -> np.ndarray:
    """
    Zero-phase Butterworth bandpass (cascaded HP + LP, forward + reverse).
    FaceHealth uses this with lo=0.7 Hz, hi=3.0 Hz (42-180 BPM).
    """
    from scipy.signal import butter, filtfilt
    # 2nd order Butterworth
    b_hp, a_hp = butter(2, lo / (fs / 2), btype='high')
    b_lp, a_lp = butter(2, hi / (fs / 2), btype='low')
    y = filtfilt(b_hp, a_hp, x)
    y = filtfilt(b_lp, a_lp, y)
    return y
```

#### SQI (Signal Quality Index)

```python
# From rppg.ts:273-279
def sqi_from_bvp(bvp: np.ndarray, fs: float) -> float:
    """
    Signal Quality Index: peak power / total band power in HR range.
    Range: 0 (noise) to 1 (clean periodic signal).
    FaceHealth gate: SQI >= 0.45 for reliable reading.
    """
    if len(bvp) < fs * 4:
        return 0.0
    x = bvp - bvp.mean()
    freqs = np.fft.rfftfreq(len(x), 1.0 / fs)
    psd = np.abs(np.fft.rfft(x)) ** 2
    # HR band: 0.7 - 3.0 Hz (42-180 BPM)
    band_mask = (freqs >= 0.7) & (freqs <= 3.0)
    if not band_mask.any():
        return 0.0
    band_power = psd[band_mask].sum()
    peak_power = psd[band_mask].max()
    return float(peak_power / (band_power + 1e-12))
```

### Class-Level Arousal (How to Use in VIGILENS)

> [!IMPORTANT]
> **Privacy constraint**: VIGILENS must NOT output per-student heart rate. Use class-mean HR variability as an arousal *proxy* only. This is an experimental aggregate signal.

```python
# File: worker/arousal_proxy.py (NEW)
# Class-level arousal from aggregate HR variability

import numpy as np
from typing import List, Optional


def class_arousal_index(
    hr_estimates: List[float],
    baseline_hr: float = 72.0,
) -> Optional[dict]:
    """
    Aggregate class-level arousal proxy from individual HR estimates.

    NOT per-student output — only class mean + variability.
    Returns None if fewer than 3 HR estimates.
    """
    if len(hr_estimates) < 3:
        return None

    hrs = np.array(hr_estimates)
    mean_hr = float(hrs.mean())
    std_hr = float(hrs.std())

    # Arousal index: normalized deviation from baseline
    # Higher HR = higher arousal; more variance = mixed engagement
    arousal = min(1.0, max(0.0, (mean_hr - baseline_hr + 10) / 30.0))
    uniformity = max(0.0, 1.0 - std_hr / 15.0)

    return {
        "class_mean_hr": round(mean_hr, 1),
        "class_hr_std": round(std_hr, 1),
        "arousal_index": round(arousal, 2),
        "uniformity": round(uniformity, 2),
        "n_measured": len(hr_estimates),
        "note": "Experimental aggregate — not individual measurement",
    }
```

---

## 10. Enhancement 9 — EQI Composite Metric

### Formula

Engagement Quality Index — a single 0-100 score combining all signals:

$$
\text{EQI} = w_1 \cdot \text{TTOI} + w_2 \cdot (100 - \text{HDC\%}) + w_3 \cdot (100 - \text{Drowsy\%}) + w_4 \cdot \text{Confidence}
$$

Default weights:

| Factor | Weight | Why |
|--------|--------|-----|
| TTOI | 0.50 | Core metric — orientation is the strongest signal |
| Anti-head-down | 0.20 | Head-down without note-taking mode = disengaged |
| Anti-drowsy | 0.15 | Drowsy students are definitely not engaged |
| Confidence | 0.15 | Low-confidence windows should pull EQI down |

```python
def compute_eqi(
    ttoi: Optional[float],
    head_down_cue_pct: float,
    drowsy_cue_pct: float,
    confidence: int,
    *,
    w_ttoi: float = 0.50,
    w_hdc: float = 0.20,
    w_drowsy: float = 0.15,
    w_conf: float = 0.15,
) -> Optional[float]:
    """
    Engagement Quality Index: single 0-100 composite.
    Returns None if TTOI is None (insufficient coverage).
    """
    if ttoi is None:
        return None
    anti_hdc = 100.0 - head_down_cue_pct
    anti_drowsy = 100.0 - drowsy_cue_pct
    raw = w_ttoi * ttoi + w_hdc * anti_hdc + w_drowsy * anti_drowsy + w_conf * confidence
    return round(min(100.0, max(0.0, raw)), 1)
```

### Integration

Add to each window dict in `aggregate_windows()`:

```python
eqi = compute_eqi(
    ttoi=ttoi,
    head_down_cue_pct=hdc,
    drowsy_cue_pct=drowsy_pct,
    confidence=conf["confidence"],
)
# Add to window dict:
"eqi": eqi,
```

---

## 11. Config Additions

Add these sections to `configs/default.yaml`:

```yaml
# ── NEW: Frame Quality (from FaceHealth) ──
quality:
  luma_min: 40                    # min mean brightness (FaceHealth: 70, wider for classroom)
  luma_max: 230                   # max mean brightness (FaceHealth: 210, wider for overhead)
  contrast_min_std: 15.0          # min stddev on face crop
  stillness_window_sec: 1.0       # nose tracking window
  stillness_max_ratio: 0.35       # displacement / face_width threshold
  eyewear_edge_threshold: 28      # gradient threshold for glasses heuristic
  eyewear_density_threshold: 0.22 # edge density for glasses
  eyewear_vote_window: 15         # frames for majority vote

# ── NEW: EAR Drowsiness ──
ear:
  drowsy_threshold: 0.21          # EAR below this = eyes closing
  blink_threshold: 0.19           # EAR below this = definite blink
  drowsy_consecutive_sec: 2.0     # closed this long = drowsy cue

# ── NEW: Confidence Scoring ──
confidence:
  weight_observation: 0.30
  weight_agreement: 0.25
  weight_coverage: 0.20
  weight_tier2: 0.15
  weight_fps: 0.10
  high_threshold: 70
  medium_threshold: 45

# ── NEW: EQI Composite ──
eqi:
  weight_ttoi: 0.50
  weight_head_down: 0.20
  weight_drowsy: 0.15
  weight_confidence: 0.15

# ── NEW: Decline Interpolation ──
decline:
  # ... existing keys ...
  max_interpolation_gap_windows: 2  # interpolate TTOI gaps up to 2 windows (60s)
```

---

## 12. File Change Summary

### New Files to Create

| File | Purpose | Lines (est.) |
|------|---------|-------------|
| `worker/frame_quality.py` | Frame quality gating (§2 above) | ~180 |
| `worker/ear_tracker.py` | EAR drowsiness detection (§3 above) | ~100 |
| `worker/skin_roi.py` | Skin ROI luma extraction (§7 above) | ~70 |
| `worker/arousal_proxy.py` | Class-level rPPG arousal (§9 above) | ~40 |

### Existing Files to Modify

| File | Changes |
|------|---------|
| `worker/features.py` | Add `ear_avg`, `blink_closed`, `drowsy_cue`, `frame_quality_score` to `SeatFrameFeature`; add `STATE_DROWSY_CUE`; call quality + EAR in `fuse_seat_feature()` |
| `worker/aggregation.py` | Add `resample_features()`; add `window_confidence()`; add `compute_eqi()`; output new fields per window |
| `worker/capture.py` | Widen luma gate from `< 8.0` to use `FrameQuality` |
| `worker/drop_events.py` | Add `interpolate_ttoi_gaps()` |
| `worker/config.py` | Add accessors for new config sections (`quality`, `ear`, `confidence`, `eqi`) |
| `configs/default.yaml` | Add new sections (§11 above) |
| `worker/vision_mediapipe.py` | No changes needed — already returns full 478-pt landmarks |

### Key Constants Reference Table

| Constant | Value | Source | Used In |
|----------|-------|--------|---------|
| `LUMA_MIN` | 40 | FaceHealth 70, widened | Quality gate |
| `LUMA_MAX` | 230 | FaceHealth 210, widened | Quality gate |
| `CONTRAST_MIN_STD` | 15.0 | Derived | Quality gate |
| `STILLNESS_MAX_RATIO` | 0.35 | FaceHealth exact | Quality gate |
| `STILLNESS_WINDOW_SEC` | 1.0 | FaceHealth exact (1000ms) | Quality gate |
| `EYEWEAR_EDGE_THRESHOLD` | 28 | FaceHealth exact | Eyewear heuristic |
| `EYEWEAR_DENSITY_THRESHOLD` | 0.22 | FaceHealth exact | Eyewear heuristic |
| `EYEWEAR_VOTE_WINDOW` | 15 | FaceHealth exact | Eyewear heuristic |
| `EYEWEAR_CLEAR_MAJORITY` | 0.55 | FaceHealth exact | Eyewear heuristic |
| `EAR_DROWSY_THRESHOLD` | 0.21 | Literature (Soukupová) | EAR tracker |
| `EAR_BLINK_THRESHOLD` | 0.19 | Literature (Soukupová) | EAR tracker |
| `DROWSY_CONSECUTIVE_SEC` | 2.0 | NHTSA standard | EAR tracker |
| `SQI_GATE` | 0.45 | FaceHealth exact | rPPG quality |
| `HR_LO` | 0.7 Hz (42 BPM) | FaceHealth exact | rPPG bandpass |
| `HR_HI` | 3.0 Hz (180 BPM) | FaceHealth exact | rPPG bandpass |
| `SKIN_LUMA_MIN` | 70 | FaceHealth exact | Skin ROI |
| `SKIN_LUMA_MAX` | 210 | FaceHealth exact | Skin ROI |
| `Cb_MIN / Cb_MAX` | 77 / 127 | FaceHealth exact | Skin tone check |
| `Cr_MIN / Cr_MAX` | 133 / 173 | FaceHealth exact | Skin tone check |
| Confidence `high` | ≥ 70 | FaceHealth exact | Window label |
| Confidence `medium` | ≥ 45 | FaceHealth exact | Window label |

---

> [!TIP]
> **Implementation order**: Follow the phase numbers (1→9). Each phase is independently testable. Phases 1-4 are pure Python backend changes with no frontend work. Phase 5 (Edge Landmarking) is the first one needing frontend changes.

> [!CAUTION]
> **Privacy**: Never store per-student EAR, HR, or face crops. All new signals must be **aggregated to class level** before storage. The existing `privacy.store_face_crops: false` and `privacy.store_embeddings: false` config flags apply to all new features.
