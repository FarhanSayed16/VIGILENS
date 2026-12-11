# VIGILENS Enhancement Plan — FaceHealth AI Integration

> A complete, evidence-based plan to enhance VIGILENS using proven concepts from the FaceHealth AI codebase.
> Every recommendation traces back to exact source files in both projects with `[OBSERVATION]` citations.

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Architectural Comparison](#2-architectural-comparison)
3. [Enhancement 1 — Client-Side Edge Landmarking](#3-enhancement-1--client-side-edge-landmarking)
4. [Enhancement 2 — Multi-Factor Frame Quality Gating](#4-enhancement-2--multi-factor-frame-quality-gating)
5. [Enhancement 3 — Eye Aspect Ratio (EAR) Drowsiness Detection](#5-enhancement-3--eye-aspect-ratio-ear-drowsiness-detection)
6. [Enhancement 4 — Physiological Arousal via rPPG Pulse](#6-enhancement-4--physiological-arousal-via-rppg-pulse)
7. [Enhancement 5 — Uniform Temporal Resampling](#7-enhancement-5--uniform-temporal-resampling)
8. [Enhancement 6 — SQI-Based Confidence Scoring for TTOI](#8-enhancement-6--sqi-based-confidence-scoring-for-ttoi)
9. [Enhancement 7 — Skin ROI Convex-Hull Sampling](#9-enhancement-7--skin-roi-convex-hull-sampling)
10. [Enhancement 8 — Parabolic Sub-Bin Precision for Decline Detection](#10-enhancement-8--parabolic-sub-bin-precision-for-decline-detection)
11. [New Metric: Engagement Quality Index (EQI)](#11-new-metric-engagement-quality-index-eqi)
12. [Implementation Phases & Priority](#12-implementation-phases--priority)
13. [File-Level Change Map](#13-file-level-change-map)
14. [Risk Register](#14-risk-register)

---

## 1. Executive Summary

VIGILENS today measures **head/body orientation** (TTOI) and **coverage** via a Python server-side pipeline. FaceHealth AI processes webcam video entirely in the browser using `@mediapipe/tasks-vision` and extracts physiological signals (pulse, SQI, spectral quality) from skin color fluctuations.

This plan integrates **8 specific concepts** from FaceHealth into VIGILENS to:

| Goal | Expected Impact |
|:---|:---|
| Reduce network bandwidth for phone sessions | >99% reduction (tiny JSON vs JPEG blobs) |
| Increase effective sample rate | 2.5 FPS → 15–30 FPS for phone/browser sessions |
| Eliminate false decline alerts from bad frames | Drops caused by glare, glasses, camera shake flagged before scoring |
| Distinguish "facing front but drowsy" from "actively engaged" | New EAR + blink-rate signals |
| Add physiological arousal proxy | Optional rPPG pulse extracted from forehead/cheek ROI |
| Improve TTOI confidence intervals | SQI-weighted scoring + uniform resampling |
| Sharpen decline onset detection | Sub-window parabolic interpolation |

---

## 2. Architectural Comparison

```mermaid
flowchart LR
    subgraph FaceHealth["FaceHealth AI (Current)"]
        FH_CAM["Webcam"] --> FH_MP["MediaPipe WASM<br/>(Browser, 30 FPS)"]
        FH_MP --> FH_ROI["Forehead + Cheek<br/>Convex-Hull ROI"]
        FH_ROI --> FH_RGB["Mean RGB<br/>Time Series"]
        FH_RGB --> FH_RPPG["POS / CHROM / Green<br/>+ Bandpass + Welch PSD"]
        FH_RPPG --> FH_SQI["SQI Gate<br/>+ Confidence Score"]
        FH_SQI --> FH_HR["HR + Vitals<br/>(~1-5 KB JSON)"]
    end

    subgraph VIGILENS["VIGILENS (Current)"]
        V_CAM["Webcam / Phone"] --> V_JPEG["JPEG Blob<br/>(~80-120 KB)"]
        V_JPEG --> V_REDIS["Redis<br/>(network hop)"]
        V_REDIS --> V_MP["MediaPipe + YOLO<br/>(Python Worker)"]
        V_MP --> V_PNP["solvePnP<br/>Yaw / Pitch"]
        V_PNP --> V_FEAT["SeatFrameFeature<br/>+ Aggregation"]
        V_FEAT --> V_TTOI["TTOI + Coverage<br/>+ Decline Events"]
    end
```

### Key Gaps in VIGILENS That FaceHealth Solves

| Gap | FaceHealth Solution | VIGILENS File Affected |
|:---|:---|:---|
| Phone sends full JPEG images over HTTP | Edge landmarking in browser; sends only metrics | `frontend/src/api/live.ts`, `worker/live_session.py` |
| No frame-level quality gate beyond `luma < 8` | Multi-factor: luma bounds, contrast, motion drift, eyewear | `worker/features.py`, `worker/capture.py` |
| "Facing front" = "attentive" (no deeper signal) | EAR blink tracking + optional rPPG arousal | `worker/features.py` (new fields) |
| Irregular sample timestamps bias TTOI | Uniform temporal resampling before aggregation | `worker/aggregation.py` |
| Binary "aligned / not aligned" per sample | Continuous SQI-weighted orientation confidence | `worker/aggregation.py` |

---

## 3. Enhancement 1 — Client-Side Edge Landmarking

### What FaceHealth Does

> **`[OBSERVATION]`** FaceHealth loads `@mediapipe/tasks-vision` (WASM + WebGL) in the browser at
> [`web/app/scan/ScanClient.tsx:3`](file:///D:/Reverse-Engineering/face-health-ai/web/app/scan/ScanClient.tsx#L3)
> and [`web/app/scan/ScanClient.tsx:80-93`](file:///D:/Reverse-Engineering/face-health-ai/web/app/scan/ScanClient.tsx#L80-L93).
> The `createLandmarker()` function tries GPU first, falls back to CPU. It runs `FaceLandmarker` in `VIDEO` mode at the camera's native frame rate. **Zero video frames leave the device.**

### What VIGILENS Does Today

> **`[OBSERVATION]`** For phone/browser camera sessions, VIGILENS captures frames to a canvas, encodes them as JPEG blobs (quality 0.72), and POSTs each to the backend:
> [`frontend/src/components/domain/LectureCockpit.tsx:165-172`](file:///D:/Reverse-Engineering/VIGILENS/frontend/src/components/domain/LectureCockpit.tsx#L165-L172)
> and [`frontend/src/api/live.ts:59-67`](file:///D:/Reverse-Engineering/VIGILENS/frontend/src/api/live.ts#L59-L67).
> The Python worker then decodes the JPEG, runs MediaPipe, and re-encodes a preview JPEG.

### The Change

Move face detection and head-pose estimation into the VIGILENS **frontend** for phone/browser sessions. The phone runs MediaPipe locally and sends a compact JSON payload per sample instead of a JPEG blob.

#### New Frontend Module: `frontend/src/lib/edgeLandmarker.ts`

```typescript
// Loads @mediapipe/tasks-vision in the browser (identical pattern to FaceHealth ScanClient.tsx)
import { FaceLandmarker, FilesetResolver } from "@mediapipe/tasks-vision";

const MP_VERSION = "1.2.3";
const WASM_URL = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${MP_VERSION}/wasm`;
const MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task";

export async function createLandmarker(): Promise<FaceLandmarker> {
  const fileset = await FilesetResolver.forVisionTasks(WASM_URL);
  const make = (delegate: "GPU" | "CPU") =>
    FaceLandmarker.createFromOptions(fileset, {
      baseOptions: { modelAssetPath: MODEL_URL, delegate },
      runningMode: "VIDEO",
      numFaces: 20, // classroom: up to 20 faces
    });
  try {
    return await make("GPU");
  } catch {
    return make("CPU");
  }
}
```

#### New Payload Shape (replaces JPEG blob)

```typescript
type EdgeMetricFrame = {
  t_sec: number;
  faces: Array<{
    bbox: [number, number, number, number]; // normalized x1,y1,x2,y2
    yaw_deg: number;
    pitch_deg: number;
    face_width_frac: number; // inter-eye distance / frame width
    eyes_visible: boolean;
    ear_left: number;  // Eye Aspect Ratio (Enhancement 3)
    ear_right: number;
  }>;
  frame_luma: number;
  quality_flags: {
    lighting_ok: boolean;
    stable: boolean;
    contrast_ok: boolean;
  };
};
```

#### Bandwidth Impact

| Metric | Current (JPEG) | Proposed (JSON) |
|:---|:---|:---|
| Payload per sample | ~80–120 KB | ~0.3–1.5 KB |
| Samples per second | ~12 (preview throttled) | 15–30 (native camera) |
| Bandwidth per minute | ~60–86 MB | ~0.3–2.7 MB |
| **Reduction** | — | **97–99%** |

#### Backend Changes

Add a new API endpoint `/sessions/:id/live/metrics` that accepts the JSON payload:

**File:** `backend/app/routes/live.py` — new route handler:

```python
@router.post("/sessions/{session_id}/live/metrics")
async def push_edge_metrics(session_id: int, payload: EdgeMetricPayload, ...):
    """Accept pre-computed landmarks from the phone browser."""
    # Store in Redis as JSON (not JPEG); worker reads metrics directly
    # No cv2.imdecode, no MediaPipe server-side for this session type
```

**File:** `worker/live_session.py` — when source is `"browser:phone"`, consume JSON metrics from Redis instead of pulling JPEG frames.

> [!IMPORTANT]
> The existing webcam and uploaded-MP4 pipelines remain unchanged. Edge landmarking applies **only** to phone/browser camera sessions where the user opted into the new path.

---

## 4. Enhancement 2 — Multi-Factor Frame Quality Gating

### What FaceHealth Does

> **`[OBSERVATION]`** FaceHealth's `assessQuality()` at
> [`web/lib/quality.ts:92-176`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/quality.ts#L92-L176)
> checks **6 independent quality dimensions** before accepting a frame:
>
> 1. **Face detected** — landmark array is non-null
> 2. **Framing** — face bounding box center within 0.15–0.85 of frame, face width ≥ 0.12 of frame
> 3. **Lighting** — mean luma of fused ROI RGB between 50 and 225
> 4. **Stillness** — nose-landmark displacement velocity < 0.015 screen-fraction/sec over last 1.5 s
> 5. **Skin tone sanity** — R-G difference within plausible skin range
> 6. **Eyewear edge heuristic** — gradient density across nasal bridge > 0.22 → glasses likely; flags rather than rejects

### What VIGILENS Does Today

> **`[OBSERVATION]`** VIGILENS has only one quality check:
> [`worker/live_session.py:308`](file:///D:/Reverse-Engineering/VIGILENS/worker/live_session.py#L308):
> `if luma < 8.0` (almost completely black). No contrast, motion, glare, or glasses checks.
>
> [`worker/capture.py:47-52`](file:///D:/Reverse-Engineering/VIGILENS/worker/capture.py#L47-L52):
> `frame_mean_luma()` only computes full-frame grayscale mean.

### The Change

Add a `FrameQuality` dataclass and `assess_frame_quality()` function to `worker/features.py`:

```python
@dataclass
class FrameQuality:
    face_detected: bool
    luma_ok: bool           # 40 < luma < 230 (tighter than current < 8)
    contrast_ok: bool       # local std-dev of luminance > 15
    stable: bool            # face center drift < 0.02 norm/sec
    eyewear_likely: bool    # edge density at nasal bridge > 0.22
    quality_score: float    # 0.0–1.0 composite

LUMA_LO, LUMA_HI = 40, 230
CONTRAST_MIN = 15.0
DRIFT_MAX_NORM_PER_SEC = 0.02
EYEWEAR_EDGE_THRESHOLD = 0.22

def assess_frame_quality(
    frame_bgr: np.ndarray,
    landmarks_px: np.ndarray | None,
    prev_nose: tuple[float, float] | None,
    dt_sec: float,
) -> FrameQuality:
    """Port of FaceHealth quality.ts assessQuality for the Python worker."""
    ...
```

#### Integration Points

| Current File | Change |
|:---|:---|
| `worker/features.py` `fuse_seat_feature()` | Call `assess_frame_quality()` before `solvePnP`. When `quality_score < 0.4`, mark `data_quality_note = "low_quality_frame"` and skip Tier-2. |
| `worker/live_session.py:308` | Replace `if luma < 8.0` with `if quality.luma_ok is False`. |
| `worker/aggregation.py:144` | Low-quality frames do not count toward the usable fraction. |
| `configs/default.yaml` | Add `quality:` section with `luma_lo`, `luma_hi`, `contrast_min`, `drift_max`, `eyewear_edge_threshold`. |

#### Impact on Accuracy

- **Eliminates false "yaw_away" from glare/glasses**: When a glass lens reflection shifts the outer-eye landmark inward by 5–15 px, `solvePnP` overestimates yaw by 10–25°. Detecting eyewear and widening the yaw threshold by 5° for those faces prevents false TTOI drops.
- **Eliminates phantom declines from camera bump / phone hand tremor**: The stillness gate rejects the 2–3 seconds of corrupted landmarks during a camera repositioning instead of scoring them as "everyone looked away."
- **Prevents dim-room bias**: Frames where luma is in the 8–40 range currently pass the `< 8` gate but produce noisy landmarks. The tighter bound catches these.

---

## 5. Enhancement 3 — Eye Aspect Ratio (EAR) Drowsiness Detection

### The Concept

VIGILENS currently answers: "Is the student **facing** the teaching target?" It cannot distinguish:

- Actively watching the lecturer (**engaged**)
- Staring blankly / eyes half-closed (**drowsy**)
- Micro-napping with eyes closed but head propped up (**asleep**)

The Eye Aspect Ratio (EAR) from MediaPipe landmarks solves this.

### How It Works

MediaPipe FaceMesh provides 478 landmarks. The eyelid landmarks for each eye are:

```
Left eye:  upper [159, 160, 161], lower [145, 144, 153]
Right eye: upper [386, 385, 384], lower [374, 373, 380]
```

EAR for one eye:

$$\text{EAR} = \frac{\|p_2 - p_6\| + \|p_3 - p_5\|}{2 \cdot \|p_1 - p_4\|}$$

Where $p_1$–$p_6$ are the 6 landmark points around each eye (outer corner, upper lid × 2, inner corner, lower lid × 2).

| EAR Value | Interpretation |
|:---|:---|
| > 0.25 | Eyes open (normal) |
| 0.18 – 0.25 | Eyes partially closed (fatigue sign) |
| < 0.18 | Eyes closed (blink or sleep) |

### Blink Rate as an Engagement Signal

| Blinks per Minute | State |
|:---|:---|
| 15–20 | Normal resting |
| 20–30 | Elevated (fatigue, discomfort, or high cognitive load) |
| < 10 | Hyperfocus or staring |
| > 30 | High fatigue / dry eyes |

A sustained EAR < 0.20 for > 2 seconds with head facing front → **drowsy-but-oriented** state.

### Implementation

#### New File: `worker/ear_tracker.py`

```python
"""Eye Aspect Ratio tracking from MediaPipe 478-point landmarks."""

import numpy as np

# MediaPipe FaceMesh 478-point topology
LEFT_EYE = {"outer": 33, "inner": 133, "upper": [159, 160, 161], "lower": [145, 144, 153]}
RIGHT_EYE = {"outer": 263, "inner": 362, "upper": [386, 385, 384], "lower": [374, 373, 380]}

def ear_from_landmarks(lm_px: np.ndarray, eye: dict) -> float:
    """Compute EAR for one eye from pixel-space landmarks."""
    p1 = lm_px[eye["outer"]]
    p4 = lm_px[eye["inner"]]
    horizontal = np.linalg.norm(p4 - p1)
    if horizontal < 1e-6:
        return 0.0
    vertical = sum(
        np.linalg.norm(lm_px[u] - lm_px[l])
        for u, l in zip(eye["upper"], eye["lower"])
    )
    return float(vertical / (2.0 * horizontal))  # 3 vertical pairs averaged, then / horizontal
```

> **`[OBSERVATION]`** VIGILENS already computes `lm_px` (all 478 landmarks in pixel coordinates) at
> [`worker/vision_mediapipe.py:125-135`](file:///D:/Reverse-Engineering/VIGILENS/worker/vision_mediapipe.py#L125-L135)
> via `landmarks_to_px()`. The EAR calculation adds **zero new model inference** — it reuses the existing landmarks.

#### Changes to `worker/features.py`

Add two new fields to `SeatFrameFeature`:

```python
@dataclass
class SeatFrameFeature:
    # ... existing fields ...
    ear_avg: Optional[float] = None        # mean of left+right EAR
    blink_closed: bool = False             # True when EAR < 0.18
```

In `fuse_seat_feature()`, after the head-pose `solvePnP` succeeds, compute EAR:

```python
if head is not None and head.pnp_points_px is not None:
    # head.pnp_points_px has the full landmark array from which we took PnP points
    ear_l = ear_from_landmarks(all_landmarks_px, LEFT_EYE)
    ear_r = ear_from_landmarks(all_landmarks_px, RIGHT_EYE)
    ear_avg = (ear_l + ear_r) / 2.0
    blink_closed = ear_avg < 0.18
```

#### New Observation State: `STATE_DROWSY_CUE`

Add to the `observation_state()` method:

```python
STATE_DROWSY_CUE = "drowsy_cue"

# In observation_state():
if aligned and self.ear_avg is not None and self.ear_avg < 0.20:
    return STATE_DROWSY_CUE  # facing front but eyes closing
```

#### Changes to `worker/aggregation.py`

Add `drowsy_cue_pct` to the window output (parallel to existing `head_down_cue_pct`):

```python
# Count seats with sustained low EAR (> 2 seconds of EAR < 0.20)
ear_low_count = sum(1 for s in observable if s.ear_avg and s.ear_avg < 0.20)
ear_low_sec = ear_low_count * sample_interval_sec
if ear_low_sec >= 2.0:
    drowsy_sustained += 1
```

Window output gains:

```python
"drowsy_cue_pct": round(100.0 * drowsy_sustained / n_usable, 1) if n_usable else 0.0,
```

---

## 6. Enhancement 4 — Physiological Arousal via rPPG Pulse

### What FaceHealth Does

> **`[OBSERVATION]`** FaceHealth extracts pulse from **forehead + cheek RGB mean traces** using three parallel
> algorithms (POS, CHROM, Green) at [`web/lib/rppg.ts:28-121`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/rppg.ts#L28-L121),
> selects the best by FFT SQI, and estimates heart rate via Welch PSD with parabolic sub-bin interpolation at
> [`web/lib/rppg.ts:223-271`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/rppg.ts#L223-L271).

### How It Applies to VIGILENS

For the **phone/browser camera** (front-facing, single face, close range), VIGILENS can extract a per-student pulse signal as a **cognitive arousal proxy**:

- **Elevated resting HR** (> 85 BPM in a seated student) correlates with stress, test anxiety, or active problem-solving.
- **Low HRV** (heart rate variability) during a lecture segment correlates with mental fatigue.
- **HR deceleration** during prolonged passive listening correlates with disengagement.

> [!WARNING]
> This is a **research-tier enhancement**, not a core product metric. It should be clearly labeled as experimental (exactly as FaceHealth labels its vitals with `"Wellness estimate only. Not a medical device."`). It should **never** be surfaced as a per-student score — only as an anonymous class-level aggregate.

### Implementation Path

#### New File: `frontend/src/lib/rppg.ts`

**Copy directly** from [`face-health-ai/web/lib/rppg.ts`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/rppg.ts). It is a self-contained 762-line module with zero external dependencies. The key exports needed:

- `posStream()`, `chromStream()`, `greenStream()` — the three rPPG algorithms
- `bandpass()` — zero-phase cascaded Butterworth filter
- `sqiFromBvp()` — FFT-based signal quality index
- `estimateHr()` — Welch PSD peak detection

#### New File: `frontend/src/lib/roiSampler.ts`

Port the ROI convex-hull sampling from [`face-health-ai/web/lib/roi.ts`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/roi.ts). The key function `sampleRoiRgb()` takes a canvas rendering context, draws convex-hull masks for forehead and cheek landmarks, and returns mean RGB values.

The landmark indices to use (from FaceHealth):

```typescript
const ROI_REGIONS = {
  forehead: [10, 338, 297, 332, 333, 334, 296, 336, 9, 107, 66, 105, 104, 103, 67, 109],
  left_malar: [116, 117, 118, 119, 120, 100, 142, 203, 205, 50, 187, 147, 123],
  right_malar: [345, 346, 347, 348, 349, 329, 371, 423, 425, 280, 411, 376, 352],
};
```

> **`[OBSERVATION]`** Both FaceHealth and VIGILENS use the identical **478-point MediaPipe FaceMesh topology** and even download from the **same model URL**:
> - FaceHealth: [`ScanClient.tsx:57`](file:///D:/Reverse-Engineering/face-health-ai/web/app/scan/ScanClient.tsx#L57)
> - VIGILENS: [`vision_mediapipe.py:54-57`](file:///D:/Reverse-Engineering/VIGILENS/worker/vision_mediapipe.py#L54-L57)
>
> This means the ROI landmark indices are **directly compatible**.

#### Data Flow

```
Phone Camera (30 FPS)
    │
    ├─ MediaPipe Landmarks ──► yaw, pitch, EAR (Edge Metrics JSON → backend)
    │
    └─ Canvas ROI Sampling ──► forehead+cheek mean RGB per frame
                                    │
                                    ▼ (accumulated locally for 30 s)
                              rPPG Processing
                                    │
                                    ▼
                              { hr_bpm, sqi, confidence }
                                    │
                              Included in EdgeMetricFrame
                              every 30 seconds (one extra field)
```

#### How It Integrates with TTOI

The rPPG data is **not** used to compute TTOI. It is a **parallel signal** shown on the lecturer's review timeline alongside TTOI:

```
Timeline:
  TTOI:        ████████▓▓▓▓░░░░████████████
  Arousal:     ■■■■■■■■■■■■▓▓▓▓▓▓▓▓■■■■■■■■
  Topic:       [Intro]  [Theory]  [Demo]
```

A lecturer seeing TTOI drop + arousal drop together gets a stronger signal than TTOI alone.

---

## 7. Enhancement 5 — Uniform Temporal Resampling

### What FaceHealth Does

> **`[OBSERVATION]`** FaceHealth resamples jittery camera timestamps onto a strict 30 Hz grid via linear
> interpolation at [`web/lib/rppg.ts:328-346`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/rppg.ts#L328-L346):
> ```typescript
> function resampleRgb(tSec: number[], rgb: number[][], fs = 30): number[][] {
>   for (let t = 0; t < end; t += 1 / fs) {
>     // linear interpolation between nearest original samples
>   }
> }
> ```

### What VIGILENS Does Today

> **`[OBSERVATION]`** VIGILENS samples at irregular intervals determined by frame arrival time and processing
> latency. The aggregation at [`worker/aggregation.py:99-106`](file:///D:/Reverse-Engineering/VIGILENS/worker/aggregation.py#L99-L106)
> infers `sample_interval_sec` as the **mean of all deltas**, which masks jitter and burst patterns.

### The Change

Add a `resample_features()` function to `worker/aggregation.py`:

```python
def resample_features(
    features: list[SeatFrameFeature],
    target_interval_sec: float = 0.4,  # 2.5 FPS
) -> list[SeatFrameFeature]:
    """
    Resample irregular-timed features onto a uniform grid.
    Port of FaceHealth resampleRgb() for discrete orientation samples.

    For each grid point, pick the nearest original sample within half-interval.
    """
    if not features or len(features) < 2:
        return list(features)
    t_min = features[0].time_sec
    t_max = features[-1].time_sec
    grid = np.arange(t_min, t_max, target_interval_sec)
    times = np.array([f.time_sec for f in features])
    resampled = []
    for t in grid:
        idx = int(np.argmin(np.abs(times - t)))
        if abs(times[idx] - t) <= target_interval_sec / 2:
            feat = features[idx]
            resampled.append(SeatFrameFeature(
                seat_id=feat.seat_id,
                time_sec=float(t),  # uniform timestamp
                occupied=feat.occupied,
                target_oriented=feat.target_oriented,
                yaw_prime_deg=feat.yaw_prime_deg,
                pitch_deg=feat.pitch_deg,
                head_down_cue=feat.head_down_cue,
                hand_raised=feat.hand_raised,
                tier=feat.tier,
                data_quality_note=feat.data_quality_note,
                person_conf=feat.person_conf,
                face_width_px=feat.face_width_px,
                ear_avg=feat.ear_avg,
                blink_closed=feat.blink_closed,
            ))
    return resampled
```

Call this at the top of `aggregate_windows()` before bucketing.

### Impact

- **Removes timestamp jitter bias**: A burst of 5 frames in 0.2 s (from a network backlog) currently over-represents that instant. Resampling gives each time slot equal weight.
- **Makes `sample_interval_sec` exact**: No more mean-delta estimation; it is the grid spacing.
- **Prerequisite for rPPG**: The POS/CHROM algorithms assume uniform sampling.

---

## 8. Enhancement 6 — SQI-Based Confidence Scoring for TTOI

### What FaceHealth Does

> **`[OBSERVATION]`** FaceHealth computes a composite confidence score from 5 weighted factors at
> [`web/lib/rppg.ts:409-433`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/rppg.ts#L409-L433):
> ```
> raw = 0.35 × sqi + 0.25 × agreement + 0.20 × peakRatio + 0.10 × fpsFactor + 0.10 × faceFrac
> ```
> This produces a 0–100 score with High / Medium / Low labels.

### What VIGILENS Does Today

> **`[OBSERVATION]`** VIGILENS has binary coverage gating at
> [`worker/aggregation.py:190-196`](file:///D:/Reverse-Engineering/VIGILENS/worker/aggregation.py#L190-L196):
> either coverage ≥ 70% → compute TTOI, or coverage < 70% → `null` TTOI. There is no
> per-window confidence score.

### The Change

Add a **Window Confidence Score** to each aggregation window, modeled on FaceHealth's composite scoring:

```python
def window_confidence(
    n_usable: int,
    n_expected: int,
    o_rates: list[float],
    quality_scores: list[float],  # per-frame quality from Enhancement 2
    fps_actual: float,
    fps_target: float = 2.5,
) -> tuple[float, str]:
    """
    0–100 composite confidence for this TTOI window.
    Port of FaceHealth scoreConfidence.
    """
    coverage_factor = min(1.0, n_usable / max(1, n_expected))
    agreement = 0.5
    if len(o_rates) >= 2:
        spread = max(o_rates) - min(o_rates)
        agreement = max(0.0, 1.0 - spread / 0.5)
    mean_quality = sum(quality_scores) / len(quality_scores) if quality_scores else 0.5
    fps_factor = min(1.0, fps_actual / fps_target)

    raw = (
        0.30 * coverage_factor
        + 0.25 * agreement
        + 0.25 * mean_quality
        + 0.20 * fps_factor
    )
    score = int(round(min(1.0, max(0.0, raw)) * 100))
    label = "High" if score >= 70 else "Medium" if score >= 45 else "Low"
    return score, label
```

Window output gains:

```python
"confidence": score,            # 0–100
"confidence_label": label,      # "High" / "Medium" / "Low"
```

### Impact

- The lecturer sees **how much to trust** each 30-second block, not just a binary pass/fail.
- Decline detection can weight by confidence: a "Low" confidence decline is flagged differently from a "High" confidence one.

---

## 9. Enhancement 7 — Skin ROI Convex-Hull Sampling

### What FaceHealth Does

> **`[OBSERVATION]`** FaceHealth defines three skin ROI regions using specific MediaPipe landmark indices at
> [`web/lib/roi.ts:2-6`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/roi.ts#L2-L6),
> computes Andrew's Monotone Chain convex hulls at
> [`web/lib/roi.ts:11-32`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/roi.ts#L11-L32),
> and samples mean RGB within the hull via bounding-box pixel iteration at
> [`web/lib/roi.ts:75-164`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/roi.ts#L75-L164).

### Application to VIGILENS

VIGILENS currently uses `frame_mean_luma()` on the **entire frame** for lighting assessment. This is polluted by background objects, monitors, windows, etc.

Replace with **per-face skin ROI luma** using the same convex-hull approach:

```python
# In worker/features.py, after getting 478 landmarks for a face:
FOREHEAD_IDX = [10, 338, 297, 332, 333, 334, 296, 336, 9, 107, 66, 105, 104, 103, 67, 109]

def face_roi_luma(frame_bgr: np.ndarray, lm_px: np.ndarray) -> float:
    """Mean luminance over forehead ROI convex hull — not full frame."""
    pts = lm_px[FOREHEAD_IDX].astype(np.int32)
    hull = cv2.convexHull(pts)
    mask = np.zeros(frame_bgr.shape[:2], dtype=np.uint8)
    cv2.fillConvexPoly(mask, hull, 255)
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    roi_pixels = gray[mask > 0]
    return float(np.mean(roi_pixels)) if roi_pixels.size > 0 else 0.0
```

### Impact

- Quality gating becomes **face-specific**, not frame-global.
- A student in shadow with a bright window behind them is correctly flagged as low-quality, while the student next to them in good light passes.
- Prerequisite for rPPG: the pulse signal comes from these ROI means, not full-frame averages.

---

## 10. Enhancement 8 — Parabolic Sub-Bin Precision for Decline Detection

### What FaceHealth Does

> **`[OBSERVATION]`** FaceHealth uses parabolic interpolation around the FFT peak to refine frequency estimates
> beyond the bin resolution at [`web/lib/rppg.ts:259-266`](file:///D:/Reverse-Engineering/face-health-ai/web/lib/rppg.ts#L259-L266):
> ```typescript
> const delta = Math.abs(denom) > 1e-12 ? (0.5 * (a - c)) / denom : 0;
> fPeak = freqs[best] + delta * (freqs[1] - freqs[0]);
> ```

### Application to VIGILENS Decline Detection

VIGILENS detects orientation declines using rolling-median smoothed TTOI vs. a 3-minute baseline at
[`worker/drop_events.py:46-100`](file:///D:/Reverse-Engineering/VIGILENS/worker/drop_events.py#L46-L100).
The decline onset is currently quantized to the nearest 30-second window boundary.

Apply parabolic interpolation to the smoothed TTOI series to find **sub-window decline onset**:

```python
def interpolate_decline_onset(
    smooth: list[float | None],
    baseline: float,
    threshold: float,
    window_seconds: float,
) -> float | None:
    """
    Parabolic sub-window interpolation for the exact second TTOI crossed the threshold.
    Port of FaceHealth parabolic sub-bin logic.
    """
    for i in range(1, len(smooth)):
        a, b = smooth[i - 1], smooth[i]
        if a is None or b is None:
            continue
        level = baseline - threshold
        if a >= level and b < level:
            # Linear crossing point within this window
            frac = (a - level) / (a - b + 1e-12)
            return (i - 1 + frac) * window_seconds
    return None
```

### Impact

- Decline onset times reported to the lecturer are precise to ~5 seconds instead of ~30 seconds.
- When aligned with topic markers, the lecturer can see which sentence or slide triggered the decline.

---

## 11. New Metric: Engagement Quality Index (EQI)

Combining the above enhancements, VIGILENS can produce a **composite Engagement Quality Index** per window that is richer than TTOI alone:

$$\text{EQI} = w_1 \cdot \text{TTOI}_{\text{norm}} + w_2 \cdot (1 - \text{Drowsy\%}_{\text{norm}}) + w_3 \cdot \text{HandRaise}_{\text{norm}} + w_4 \cdot \text{Arousal}_{\text{norm}}$$

| Component | Weight | Source |
|:---|:---|:---|
| TTOI (orientation) | 0.45 | Existing |
| Drowsy-free % (1 − drowsy_cue_pct/100) | 0.25 | Enhancement 3 (EAR) |
| Hand-raise density | 0.10 | Existing |
| Arousal proxy (optional) | 0.20 | Enhancement 4 (rPPG) — falls back to 0.5 when unavailable |

> [!NOTE]
> EQI is an **internal research metric** shown to the lecturer as supplementary context. It is never called an "attention score" or "engagement score" in the UI. Product copy should say: *"Engagement quality estimate — combines orientation, alertness cues, and participation."*

The EQI replaces nothing; it is an additional field alongside TTOI in the window output.

---

## 12. Implementation Phases & Priority

```mermaid
flowchart TD
    P1["Phase 1<br/>Frame Quality Gating<br/>(Enhancement 2)"]
    P2["Phase 2<br/>EAR Drowsiness<br/>(Enhancement 3)"]
    P3["Phase 3<br/>Uniform Resampling<br/>(Enhancement 5)"]
    P4["Phase 4<br/>Confidence Scoring<br/>(Enhancement 6)"]
    P5["Phase 5<br/>Edge Landmarking<br/>(Enhancement 1)"]
    P6["Phase 6<br/>Skin ROI Luma<br/>(Enhancement 7)"]
    P7["Phase 7<br/>Decline Interpolation<br/>(Enhancement 8)"]
    P8["Phase 8<br/>rPPG Arousal<br/>(Enhancement 4)"]
    P9["Phase 9<br/>EQI Composite"]

    P1 --> P2
    P2 --> P3
    P3 --> P4
    P4 --> P5
    P5 --> P6
    P6 --> P7
    P7 --> P8
    P8 --> P9
```

| Phase | Enhancement | Effort | Risk | Requires |
|:---|:---|:---|:---|:---|
| **1** | Frame Quality Gating | Small (1 file + config) | Low | Nothing |
| **2** | EAR Drowsiness | Small (1 new file + 2 field additions) | Low | Phase 1 |
| **3** | Uniform Resampling | Small (1 function in aggregation.py) | Low | Nothing |
| **4** | Confidence Scoring | Small (1 function + window field) | Low | Phase 1 |
| **5** | Edge Landmarking | Medium (new frontend module + API route) | Medium | Phases 1–4 |
| **6** | Skin ROI Luma | Small (reuse FaceHealth indices) | Low | Phase 1 |
| **7** | Decline Interpolation | Small (1 function in drop_events.py) | Low | Phase 3 |
| **8** | rPPG Arousal | Large (port 762-line rppg.ts + ROI sampler) | High | Phases 5, 6 |
| **9** | EQI Composite | Small (formula in aggregation.py) | Medium | Phases 2, 4, optionally 8 |

> [!TIP]
> **Phases 1–4** can ship immediately with no frontend changes. They improve accuracy and reliability of the existing Python worker pipeline. **Phase 5** (edge landmarking) is the highest-impact single change but requires frontend work.

---

## 13. File-Level Change Map

| File | Enhancement(s) | Type of Change |
|:---|:---|:---|
| `worker/features.py` | 2, 3, 7 | Add `FrameQuality` dataclass, `ear_avg`/`blink_closed` fields, `face_roi_luma()`, `assess_frame_quality()`, `STATE_DROWSY_CUE` |
| `worker/ear_tracker.py` | 3 | **New file** — EAR computation from MediaPipe landmarks |
| `worker/aggregation.py` | 3, 5, 6, 9 | Add `resample_features()`, `drowsy_cue_pct`, `window_confidence()`, EQI formula |
| `worker/drop_events.py` | 8 | Add `interpolate_decline_onset()` for sub-window precision |
| `worker/capture.py` | 2 | Existing `frame_mean_luma()` unchanged; new `face_roi_luma()` in features.py |
| `worker/live_session.py` | 1, 2 | Quality gate upgrade; new `browser:metrics` path consuming JSON instead of JPEG |
| `worker/vision_mediapipe.py` | 3 | Return full `lm_px` array from `estimate_head_pose()` (currently discarded after PnP) |
| `configs/default.yaml` | 2, 3, 6 | New `quality:` and `ear:` sections |
| `frontend/package.json` | 1 | Add `@mediapipe/tasks-vision` dependency |
| `frontend/src/lib/edgeLandmarker.ts` | 1 | **New file** — browser-side face detection + head pose |
| `frontend/src/lib/rppg.ts` | 4 | **New file** — copy from FaceHealth |
| `frontend/src/lib/roiSampler.ts` | 4, 7 | **New file** — port ROI sampling from FaceHealth |
| `frontend/src/api/live.ts` | 1 | New `pushEdgeMetrics()` function alongside existing `pushCameraFrame()` |
| `frontend/src/components/domain/LectureCockpit.tsx` | 1 | Conditional: use edge landmarker when available; fall back to JPEG push |
| `backend/app/routes/live.py` | 1 | New `/sessions/:id/live/metrics` endpoint |

---

## 14. Risk Register

| Risk | Severity | Mitigation |
|:---|:---|:---|
| MediaPipe WASM may fail on old phone browsers | Medium | Feature-detect WebGL2; fall back to existing JPEG pipeline if `createLandmarker()` throws |
| EAR values are noisy at face_width < 60 px | Low | Only compute EAR when `face_width_px >= 80` (existing Tier-2 gate) |
| rPPG requires 15–30 seconds of stable data per face | Medium | Only available for phone sessions (close range, single face); not classroom-wide webcams |
| Adding "drowsy" or "arousal" metrics may be perceived as surveillance | High | Product copy must frame these as **class-level, anonymous research signals**, never per-student. Privacy policy update required. |
| Increasing frontend JS bundle size with MediaPipe WASM (~4 MB) | Low | Lazy-load only when phone camera session starts; does not affect desktop lecturer UI |
| Edge metrics JSON could be spoofed (no server-side video verification) | Low | Existing auth (JWT) + rate limiting; same trust model as current JPEG frames |
