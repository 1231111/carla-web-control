# AW-HIL autostart (systemd)

Why this exists: the VM has rebooted three times in ~25 hours
(2026-11-28 ~17:30, 2026-11-29 ~15:05, 2026-11-29 17:39 local), and each
reboot stopped the manually started backend and frontend. This makes both
services start on boot and restart if they crash.

- `aw-hil-platform-api.service` — FastAPI backend on :8000, runs
  `services/platform-api/run.sh` (uvicorn, CARLA gateway client).
- `aw-hil-sim-workstation.service` — vite preview on :4173, starts after
  the backend, proxies `/api` and `/ws` to `http://localhost:8000`
  (see `apps/sim-workstation/vite.config.ts`).

Configure a reachable 8001 gateway using `AW_HIL_CARLA_GATEWAY_URL` and the workstation's `VITE_ENGINE_BACKEND_URL` in the respective service environment.

Install (once, as root): `sudo bash deploy/systemd/install.sh`

Notes:
- Units run as root, matching how the services are currently started
  manually in this VM (workspace files are root-owned).
- `vite preview` serves the last built `dist/`; after changing frontend
  code, rebuild first (`npm run build` in `apps/sim-workstation`) and
  restart the service: `systemctl restart aw-hil-sim-workstation`.
- Check logs with `journalctl -u aw-hil-platform-api -u aw-hil-sim-workstation`.
- This does not change the 3D rendering question: whether the AWSIM and
  RViz viewports render in a real browser still needs a check in the
  user's own browser.
