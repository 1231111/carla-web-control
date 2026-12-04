# AW-HIL Platform API

FastAPI backend for the autonomous-driving AI-in-the-loop test platform
(spec: `docs/PRODUCT_SPEC.md`, sections 5, 6, 9, 10, 12 Phases 0–3).

## Run

```bash
cd services/platform-api
./run.sh            # uses the repo venv at ../../.venv
# or directly:
../../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Health: `GET http://localhost:8000/health` → `{"status": "ok"}`.
Interactive docs: `http://localhost:8000/docs`.

## API

Base prefix `/api/v1`. Every REST response uses the envelope

```json
{"code": 0, "message": "success", "data": {...}, "traceId": "<uuid>"}
```

Errors use the same envelope with `code != 0` and a message.

| Method | Path | Notes |
|---|---|---|
| GET/POST | `/scenarios` | list / create |
| GET/PUT | `/scenarios/{id}` | detail / update |
| POST | `/scenarios/{id}/validate` | `{"valid": true, "issues": []}` |
| POST | `/scenarios/{id}/versions` | publishes a new version (increments `version`) |
| POST | `/scenarios/import` | import a scenario JSON body |
| GET | `/engine/status` | connected / adapter / status / capabilities / run snapshot |
| POST | `/engine/connect` | `{"adapter": "demo"}` connects the DemoAdapter |
| POST | `/engine/disconnect` | stops the run and disconnects |
| GET | `/engine/maps` | Town03 City Intersection, Town01, Town05 |
| POST | `/engine/maps/load` | `{"mapId": "Town03"}` |
| GET | `/engine/capabilities` | demo caps + CARLA caps (all false, unavailable) |
| POST | `/engine/run/start` | `{"scenarioId?", "npcCount?", "seed?", "timeScale?"}` → `{"runId"}` |
| POST | `/engine/run/pause` `/resume` `/stop` `/restart` | run state machine |
| POST | `/engine/run/step` | exactly 1 fixed tick (dt = 0.05 s) while paused |
| GET | `/engine/run/state` | current state snapshot |
| PUT | `/engine/environment` | weather / friction (0.1–0.9) / timeOfDay / rain / fog |
| PUT | `/engine/vehicle/control` | steer / throttle / brake / targetSpeed / mode / emergency |
| GET/POST | `/tasks` | list / create |
| POST | `/tasks/{id}/precheck` | `{"passed": true, "checks": [...]}` |
| POST | `/tasks/{id}/start` `/pause` `/stop` `/retry` | task state machine |
| GET | `/tasks/{id}/runs` | runs recorded for the task |

WebSocket: `/ws/v1/run/{runId}` — snapshot on connect, `{"type":"state",...}`
at ~10 Hz, `{"type":"event",...}` for collisions / near misses / emergency /
traffic-light changes. Client may send `{"type":"control",...}` and
`{"type":"environment",...}`.

## Quick curl tour

```bash
curl localhost:8000/health
curl localhost:8000/api/v1/scenarios
curl -X POST localhost:8000/api/v1/engine/connect -H 'Content-Type: application/json' -d '{"adapter":"demo"}'
curl -X POST localhost:8000/api/v1/engine/run/start -H 'Content-Type: application/json' -d '{"seed":42,"npcCount":8,"timeScale":1}'
curl localhost:8000/api/v1/engine/run/state
curl -X PUT localhost:8000/api/v1/engine/environment -H 'Content-Type: application/json' -d '{"friction":0.3}'
curl -X POST localhost:8000/api/v1/engine/run/pause
curl -X POST localhost:8000/api/v1/engine/run/step
curl -X POST localhost:8000/api/v1/engine/run/resume
curl -X POST localhost:8000/api/v1/engine/run/stop
```

## Simulation core (`app/simulation.py`)

- Fixed step `dt = 0.05 s`, deterministic seeded RNG (default seed 42).
- Ego: pure-pursuit waypoint following on a square loop around the city
  intersection, starting at (3.5, −70) heading north, ~8 m/s, slowing to
  ~4 m/s in turns. Yaw is reported in **degrees** (CARLA/AWSIM convention).
- NPCs: 4 lanes (NB x=3.5, SB x=−3.5, EB y=−3.5, WB y=3.5), types
  sedan/SUV/van/bus with real lengths, desired speed 7–11 m/s (seeded),
  spawned sorted per lane with spacing ≥ length + 3 m.
- Real collision avoidance: same-lane following with safe gap
  `leader/2 + own/2 + 3 + speed*0.8`; traffic lights (24 s cycle: NS green
  0–10, yellow 10–12, EW green 12–22, yellow 22–24) stop vehicles at the
  stop line; intersection-conflict yielding by front-bumper distance to
  the shared conflict point; vehicles already inside the intersection
  continue. Friction `mu` sets `max decel = mu*9.81*0.8`, so stopping
  distance really grows as `mu` falls.
- TTC is computed from the real nearest-NPC distance and closing speed
  along the line to the ego (never a `sin()` formula). Collisions are
  detected with SAT rectangle overlap; near misses are same-lane bumper
  gaps < 2.5 m. Events are kept (max 200, last 20 in the snapshot).
- `SimulatorAdapter` ABC with `DemoAdapter` (real, in-process) and
  `CARLAAdapter` (stub: every capability false, `connect` returns
  `{"connected": false, "reason": "CARLA server not configured /
  not connected — DemoAdapter in use"}`).

## Storage

**In-memory only in this phase.** Scenarios, tasks, run history and the
running simulation live in process memory; restarting the server resets
them. No Postgres/Redis/MinIO yet — that is Phase 1 full-stack work
(spec §4, §12). Single run at a time; access is serialised with one
asyncio lock.

## Demo vs real

All data served by this backend is **Demo** data (`"source": "demo"` in
engine status, `DemoAlgorithm`, `DemoAdapter`). Nothing here claims a
real CARLA connection or real test results. Demo results must not be
mixed into real test reports unless the report is explicitly marked Demo.

## Known limitations

- Ego loop is the small square around the intersection from the spec
  (waypoints (3.5,−70) → (3.5,3.5) → (−3.5,3.5) → (−3.5,−3.5) →
  (3.5,−3.5) → repeat); after the first approach the ego stays inside
  the intersection box, so NPCs yield to it via the conflict rule and
  the "≈44 s loop" figure in the task brief is not reproduced literally
  (one small-square lap is ≈5 s at 8 m/s with turn slowing).
- NPCs drive straight through and wrap to the far end of their lane;
  no lane changes, pedestrians, or sensor streams yet (state only, via
  REST + WebSocket — no camera/LiDAR payloads).
- No auth/RBAC, persistence, or multi-run support yet.
