# AW-HIL autostart (systemd)

Why this exists: the VM has rebooted three times in ~25 hours
(2026-11-28 ~17:30, 2026-11-29 ~15:05, 2026-11-29 17:39 local), and each
reboot stopped the manually started backend and frontend. This makes both
services start on boot and restart if they crash.

- `aw-hil-platform-api.service` — FastAPI backend on :8000, runs
  `modules/platform/services/platform-api/run.sh` (uvicorn, CARLA gateway client).
- `aw-hil-sim-workstation.service` runs Vite preview on port 4173 after
  the platform starts. [vite.platform.config.ts](../../apps/sim-workstation/vite.platform.config.ts)
  forwards `/api`, `/engine-api` and `/engine-ws` to the platform through
  `VITE_BACKEND_URL=http://localhost:8000`.

Set `AW_HIL_CARLA_GATEWAY_URL` in the **platform service** environment.
Keep execution keys out of Vite. The template does not start CARLA, the
simulation runtime or cloud control. Review the [migration guide](../../docs/run-deployment-migration.md)
before changing origin restrictions or moving existing archives.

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
