/**
 * On-device MediaPipe face landmarks for phone sessions.
 * Sends compact metrics instead of relying only on JPEG uploads.
 */
import {
  FaceLandmarker,
  FilesetResolver,
  type FaceLandmarkerResult,
} from "@mediapipe/tasks-vision";

const MP_VERSION = "0.10.14";
const WASM_URL = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${MP_VERSION}/wasm`;
const MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task";

/** MediaPipe indices for solvePnP (must match worker/vision_mediapipe.py). */
const IDX = {
  nose: 1,
  chin: 152,
  leftEyeOuter: 33,
  rightEyeOuter: 263,
  mouthLeft: 61,
  mouthRight: 291,
} as const;

export type EdgeFace = {
  bbox: [number, number, number, number];
  eyes_visible: boolean;
  face_width_px: number;
  landmarks6: [number, number][];
  quality_note?: string | null;
};

export type EdgeMetricFrame = {
  time_sec: number;
  frame_width: number;
  frame_height: number;
  faces: EdgeFace[];
};

/** Nose history for stillness (primary face only). */
type NoseSample = { t: number; x: number; y: number };
const noseHistory: NoseSample[] = [];
const STILLNESS_WINDOW_SEC = 1.0;
const STILLNESS_MAX_RATIO = 0.35;
const LUMA_MIN = 40;
const LUMA_MAX = 230;

function sampleBoxLuma(
  ctx: CanvasRenderingContext2D,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): number | null {
  const w = Math.max(1, Math.floor(x2 - x1));
  const h = Math.max(1, Math.floor(y2 - y1));
  if (w < 4 || h < 4) return null;
  try {
    const data = ctx.getImageData(Math.floor(x1), Math.floor(y1), w, h).data;
    let sum = 0;
    let n = 0;
    for (let i = 0; i < data.length; i += 16) {
      const r = data[i];
      const g = data[i + 1];
      const b = data[i + 2];
      sum += 0.2126 * r + 0.7152 * g + 0.0722 * b;
      n += 1;
    }
    return n > 0 ? sum / n : null;
  } catch {
    return null;
  }
}

function assessFaceQuality(opts: {
  face: { x: number; y: number }[];
  width: number;
  height: number;
  timeSec: number;
  faceWidthPx: number;
  bbox: [number, number, number, number];
  isPrimary: boolean;
  lumaCtx?: CanvasRenderingContext2D | null;
}): string | null {
  const { face, width, height, timeSec, faceWidthPx, bbox, isPrimary, lumaCtx } =
    opts;
  if (faceWidthPx < 18) return "low_contrast";

  if (lumaCtx) {
    const luma = sampleBoxLuma(lumaCtx, bbox[0], bbox[1], bbox[2], bbox[3]);
    if (luma != null && (luma < LUMA_MIN || luma > LUMA_MAX)) {
      return "poor_lighting";
    }
  }

  if (!isPrimary) return null;
  const nose = face[IDX.nose];
  if (!nose) return null;
  const nx = nose.x * width;
  const ny = nose.y * height;
  noseHistory.push({ t: timeSec, x: nx, y: ny });
  const cutoff = timeSec - STILLNESS_WINDOW_SEC;
  while (noseHistory.length && noseHistory[0].t < cutoff) {
    noseHistory.shift();
  }
  if (noseHistory.length >= 5 && faceWidthPx > 1) {
    let dist = 0;
    for (let i = 1; i < noseHistory.length; i++) {
      const a = noseHistory[i - 1];
      const b = noseHistory[i];
      dist += Math.hypot(b.x - a.x, b.y - a.y);
    }
    if (dist / faceWidthPx > STILLNESS_MAX_RATIO) {
      return "camera_moving";
    }
  }
  return null;
}

export async function createEdgeLandmarker(): Promise<FaceLandmarker> {
  const fileset = await FilesetResolver.forVisionTasks(WASM_URL);
  const make = (delegate: "GPU" | "CPU") =>
    FaceLandmarker.createFromOptions(fileset, {
      baseOptions: { modelAssetPath: MODEL_URL, delegate },
      runningMode: "VIDEO",
      numFaces: 20,
    });
  try {
    return await make("GPU");
  } catch {
    return await make("CPU");
  }
}

function lmPx(
  face: { x: number; y: number }[],
  idx: number,
  w: number,
  h: number,
): [number, number] {
  const p = face[idx];
  return [p.x * w, p.y * h];
}

export function resultToEdgeFrame(
  result: FaceLandmarkerResult,
  opts: {
    width: number;
    height: number;
    timeSec: number;
    lumaCtx?: CanvasRenderingContext2D | null;
  },
): EdgeMetricFrame {
  const { width, height, timeSec, lumaCtx } = opts;
  const faces: EdgeFace[] = [];
  const list = result.faceLandmarks || [];
  let primary = true;
  for (const face of list) {
    if (!face || face.length < 300) continue;
    const left = lmPx(face, IDX.leftEyeOuter, width, height);
    const right = lmPx(face, IDX.rightEyeOuter, width, height);
    const eyeDist = Math.hypot(right[0] - left[0], right[1] - left[1]);
    const eyes =
      eyeDist >= 18 &&
      left[0] >= 0 &&
      right[0] >= 0 &&
      left[0] < width &&
      right[0] < width &&
      left[1] >= 0 &&
      right[1] >= 0 &&
      left[1] < height &&
      right[1] < height;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const p of face) {
      const x = p.x * width;
      const y = p.y * height;
      if (x < minX) minX = x;
      if (y < minY) minY = y;
      if (x > maxX) maxX = x;
      if (y > maxY) maxY = y;
    }
    const pad = Math.max(4, eyeDist * 0.35);
    const bbox: [number, number, number, number] = [
      Math.max(0, minX - pad),
      Math.max(0, minY - pad),
      Math.min(width - 1, maxX + pad),
      Math.min(height - 1, maxY + pad),
    ];
    const quality_note = assessFaceQuality({
      face,
      width,
      height,
      timeSec,
      faceWidthPx: eyeDist,
      bbox,
      isPrimary: primary,
      lumaCtx,
    });
    primary = false;
    faces.push({
      bbox,
      eyes_visible: eyes,
      face_width_px: eyeDist,
      landmarks6: [
        lmPx(face, IDX.nose, width, height),
        lmPx(face, IDX.chin, width, height),
        left,
        right,
        lmPx(face, IDX.mouthLeft, width, height),
        lmPx(face, IDX.mouthRight, width, height),
      ],
      quality_note,
    });
  }
  return {
    time_sec: timeSec,
    frame_width: width,
    frame_height: height,
    faces,
  };
}

const lumaCanvas =
  typeof document !== "undefined" ? document.createElement("canvas") : null;

export function detectEdgeFrame(
  landmarker: FaceLandmarker,
  video: HTMLVideoElement,
  timeSec: number,
): EdgeMetricFrame | null {
  const w = video.videoWidth;
  const h = video.videoHeight;
  if (!w || !h) return null;
  const ts = performance.now();
  const result = landmarker.detectForVideo(video, ts);
  let lumaCtx: CanvasRenderingContext2D | null = null;
  if (lumaCanvas) {
    const maxW = 320;
    const scale = Math.min(1, maxW / w);
    lumaCanvas.width = Math.max(1, Math.round(w * scale));
    lumaCanvas.height = Math.max(1, Math.round(h * scale));
    const ctx = lumaCanvas.getContext("2d", { willReadFrequently: true });
    if (ctx) {
      ctx.drawImage(video, 0, 0, lumaCanvas.width, lumaCanvas.height);
      lumaCtx = ctx;
    }
  }
  return resultToEdgeFrame(result, {
    width: lumaCtx && lumaCanvas ? lumaCanvas.width : w,
    height: lumaCtx && lumaCanvas ? lumaCanvas.height : h,
    timeSec,
    lumaCtx,
  });
}
