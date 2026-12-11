# FaceHealth techniques adapted for VIGILENS

VIGILENS stays a **class-level orientation** tool (faced the front, coverage honesty, topics). It does not measure attention, emotion, engagement scores, or physiology.

This note records what we took from FaceHealth-style ideas and what we rejected.

## Shipped

| Piece | Role in VIGILENS |
|-------|------------------|
| Multi-factor frame quality | Bad light / washout / camera motion → sample is **unobservable**, not a fake zero |
| Forehead skin ROI luma | Face lighting check when landmarks exist (not pulse) |
| Uniform resampling | Fair TTOI windows when phone timestamps burst |
| Decline onset interpolation | Class decline start can fall between 30 s window edges |
| On-device edge landmarks (phone) | MediaPipe in the browser at ~10 Hz; worker paced by metrics (not sparse JPEG); JPEG ~3/s for preview only |

Seats still come only from **stable faces with both eyes** (`P1`, `P2`, …). Empty chairs are not invented.

## Rejected (on purpose)

| FaceHealth idea | Why not in VIGILENS |
|-----------------|---------------------|
| EAR “drowsiness” | Sounds like per-student surveillance; product is orientation, not alertness |
| High/Medium/Low confidence score | Coverage honesty already gates TTOI; no new engagement-like badge |
| EQI / engagement index | Conflicts with “not attention / not engagement” |
| rPPG pulse / arousal | Biometric; out of scope and privacy-sensitive |
| Eyewear hard gate | Soft tip only — glasses never remove a registered face |

## Lecturer copy

Use: “Camera clear”, “Hold still”, “Hard to measure”, “Registering faces…”.

Do not use: drowsy, arousal, engagement score, attention score.
