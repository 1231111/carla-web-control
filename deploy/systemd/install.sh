#!/usr/bin/env bash
# Install AW-HIL autostart (systemd). Run once as root from anywhere:
#   sudo bash deploy/systemd/install.sh
# What it does: copies the two unit files to /etc/systemd/system, reloads
# systemd, enables both services and starts them now. After this, a VM
# reboot brings the backend (:8000) and workstation (:4173) back on their
# own — no more manual restart after every reboot.
# Verify after install:
#   systemctl status aw-hil-platform-api aw-hil-sim-workstation --no-pager
#   curl -s http://localhost:8000/health
#   curl -s -o /dev/null -w "%{http_code}\n" http://localhost:4173/sim-workstation
# Remove autostart again with:
#   sudo systemctl disable --now aw-hil-sim-workstation aw-hil-platform-api
set -e
cd "$(dirname "$0")"
cp aw-hil-platform-api.service aw-hil-sim-workstation.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now aw-hil-platform-api.service aw-hil-sim-workstation.service
sleep 3
curl -sf http://localhost:8000/health
curl -sf -o /dev/null http://localhost:4173/sim-workstation
echo "AW-HIL autostart installed and both services responding."
