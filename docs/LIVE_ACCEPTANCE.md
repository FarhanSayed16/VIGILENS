# Live lecture acceptance (phone / webcam)

Product finish line: a lecturer runs a **live** lecture without drawing seats. Faces register themselves. Upload/offline is secondary.

## Before you start

1. Docker Postgres + Redis healthy (`docker compose ps`).
2. Backend with **real** worker:
   ```powershell
   $env:USE_FAKE_WORKER = "false"
   $env:PYTHONPATH = "D:\VIGILENS;D:\VIGILENS\backend"
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```
3. Frontend: `npm run dev` → use the **Network HTTPS** URL on the phone (e.g. `https://192.168.x.x:5173`).
4. On the phone: Advanced → Proceed past the certificate warning → Allow camera.
5. Restart the API after changing `worker/` so the live loop reloads.

## Checklist

| # | Step | Pass when |
|---|------|-----------|
| 1 | Room with **no** drawn seats → New session → Phone “This phone’s camera” → Console | Start is allowed (no “calibrate seats” error) |
| 2 | Allow camera → Start lecture → hold still ~2 s facing the lens | Status moves from registering / hold still → `P1` (or “N people registered”) |
| 3 | Wave the phone while a face is visible | Live box may show; seat does **not** lock until still; hint mentions hold still |
| 4 | Cover the lens / no face | Zero registered seats (not six grey tiles) |
| 5 | Status / preview updates while live | Hint and seat map refresh within ~1 s; metrics path ~10 Hz (not stuck waiting for rare JPEGs) |
| 6 | Keep at least one face locked for ≥30 s | First class window can appear — **no 30s “faced the front” number until a face has locked** |
| 7 | Stop → Review | Tiles are `P1`, `P2`, … “registered faces this session” — not Extra / drawn chairs |
| 8 | (Optional) Edge fails → JPEG fallback | Pill shows “JPEG fallback”; lecture still runs |

## Important

- **`USE_FAKE_WORKER=false` is required** for real faces. Fake worker is synthetic only.
- Do **not** expect a TTOI / “faced the front” window in the first seconds — wait until faces are registered, then ~30 s.
- Upload sessions are a **secondary** path and may still expect room geometry; live does not.

## Automated smoke (repo)

```powershell
cd D:\VIGILENS
.\backend\.venv\Scripts\python.exe -m pytest tests/unit/test_face_registrar.py tests/unit/test_edge_metrics.py tests/unit/test_frame_quality.py tests/unit/test_live_face_smoke.py tests/unit/test_thresholds.py -q
```

These cover lock / move / zero-face / edge JSON → sightings / config accessors. Steps 1–8 above still need one manual LAN pass.

## Failures to fix immediately

- Start requires drawn seats → live start gate (should already be gone)
- Grey empty seat grid on phone → overlay / room boxes still drawn
- Hint stuck on black frames with a working camera → ingest / HTTPS / Allow
- Fake worker / “synthetic” hint while testing phone → set `USE_FAKE_WORKER=false` and restart
- No windows after a long live run with no `P1` → face never locked; hold still facing the lens
