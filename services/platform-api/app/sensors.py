"""Sensor models — LiDAR / radar / camera (Phase 4 precision upgrade).

Spec §2.4 (requirements doc): sensor parameters (resolution, frame
rate, range, noise level) configurable; sensor faults (occlusion /
failure) supported. All values below are the *code* defaults; the
error thresholds the precision report checks against are OUR PROPOSED
values, not spec values — see docs/assumptions.md A14.

Models (2D, ego frame, x forward / y left):
- LiDAR: N rays over 360 deg. Each ray is cast against every actor's
  oriented bounding box (slab test in the box frame); the nearest hit
  wins, so nearer actors occlude farther ones. Range noise is Gaussian
  (sigma configurable); a per-ray dropout probability drops points.
- Radar: per actor inside max range and the horizontal FOV, range +
  radial velocity (relative velocity projected on the line of sight,
  quantised to velocityResolution when it is > 0; 0 = off) + bearing,
  each with its own Gaussian noise sigma.
- Camera: per actor inside max range and the horizontal FOV, a
  detection with range estimate + bearing (angular noise sigma). A
  single-coefficient radial distortion (pinhole model) shifts the
  bearing: bearing_meas = atan(tan(bearing) * (1 + k1 * tan(bearing)^2)).
- GNSS (P11): position fix = ego pose + Gaussian horizontal noise.
- IMU (P11): longitudinal/lateral accel + yaw gyro from the ego state,
  each with Gaussian noise; accelBias (x axis) and gyroBiasDeg (z axis)
  model constant zero-offsets.
- Ultrasonic (P11): nearest obstacle inside max range and the FOV,
  range + Gaussian noise; dropout drops the reading.
- Faults per sensor: "none" | "blocked" (covered: no returns) |
  "failed" (sensor down: no returns). The fault is reported in the
  scan output so an algorithm can be tested for fault tolerance.
- P11: rain/fog intensity (P10 environment input, 0..1 each) scales
  the optical (LiDAR/camera) noise sigma via optical_noise_multiplier:
  1 + 0.5*rain + 0.5*fog (a P11 proposal, see assumptions A79).
  Radar/IMU/GNSS/ultrasonic are unaffected (mm-wave / inertial /
  satellite / acoustic).

Every scan returns ground truth AND measurements, plus error
statistics (mean / max / RMSE) computed on matched detections. With
all noise sigmas = 0 and dropout = 0, measurements equal ground
truth exactly (asserted by the tests).

Determinism: a SensorSuite owns one ``random.Random(seed)``; scans
draw noise in a fixed order (LiDAR rays in angle order, then radar
actors, then camera actors, then IMU, then ultrasonic), so the same
suite + same state gives the same scan. The simulation itself is
unaffected by sensor noise.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_SENSOR_CONFIG = {
    "lidar": {
        "channels": 32,          # rays per revolution
        "fovDeg": 360.0,
        "maxRange": 100.0,       # m
        "rangeSigma": 0.05,      # m, Gaussian range noise
        "dropout": 0.0,          # per-ray drop probability
        "frameRateHz": 10,
        "fault": "none",         # none | blocked | failed
    },
    "radar": {
        "maxRange": 150.0,       # m
        "fovDeg": 120.0,         # deg, horizontal field of view (P11)
        "velocityResolution": 0.0,  # m/s, radial-velocity quantisation (P11; 0 = off)
        "rangeSigma": 0.10,      # m
        "velocitySigma": 0.20,   # m/s, radial velocity noise
        "azimuthSigmaDeg": 0.5,  # deg
        "dropout": 0.0,
        "frameRateHz": 15,
        "fault": "none",
    },
    "camera": {
        "fovDeg": 120.0,         # horizontal field of view
        "resolutionPx": 1920,    # horizontal resolution
        "maxRange": 80.0,        # m
        "angleSigmaDeg": 0.3,    # deg, bearing noise
        "rangeSigma": 1.0,       # m, range-estimate noise
        "distortion": 0.0,       # P11: radial distortion k1, -1..1
        "dropout": 0.0,          # P11: per-detection drop probability
        "frameRateHz": 30,
        "fault": "none",
    },
    # P11: GNSS fix = ego pose + Gaussian horizontal noise.
    "gnss": {
        "frameRateHz": 10,
        "positionSigma": 0.5,    # m, horizontal position noise
        "fault": "none",
    },
    # P11: IMU truth comes from the ego state (accel / lateralAccel /
    # yawRateDeg); accelBias applies to the x axis, gyroBiasDeg to z.
    "imu": {
        "frameRateHz": 100,
        "accelSigma": 0.05,      # m/s^2
        "gyroSigmaDeg": 0.1,     # deg/s
        "accelBias": 0.0,        # m/s^2
        "gyroBiasDeg": 0.0,      # deg/s
        "fault": "none",
    },
    # P11: ultrasonic = nearest obstacle within range/FOV.
    "ultrasonic": {
        "maxRange": 5.0,         # m
        "fovDeg": 60.0,          # deg
        "rangeSigma": 0.02,      # m
        "dropout": 0.0,
        "frameRateHz": 10,
        "fault": "none",
    },
}

# P11 proposal (assumptions A79): optical noise multiplier from rain/fog
# intensity (each 0..1). 0.5 per unit of rain and per unit of fog, so at
# full rain + full fog the optical sigma doubles.
OPTICAL_NOISE_RAIN_GAIN = 0.5
OPTICAL_NOISE_FOG_GAIN = 0.5


def optical_noise_multiplier(rain: float = 0.0, fog: float = 0.0) -> float:
    """LiDAR/camera noise sigma multiplier from rain/fog intensity.

    rain/fog are intensities in 0..1 (P10 environment values).
    Returns 1 + 0.5*rain + 0.5*fog (clamped inputs).
    """
    r = max(0.0, min(1.0, float(rain)))
    f = max(0.0, min(1.0, float(fog)))
    return 1.0 + OPTICAL_NOISE_RAIN_GAIN * r + OPTICAL_NOISE_FOG_GAIN * f

FAULTS = {"none", "blocked", "failed"}


def validate_sensor_config(cfg: dict) -> dict:
    """Validate a (partial) sensor config, return the merged config."""
    merged = {k: dict(v) for k, v in DEFAULT_SENSOR_CONFIG.items()}
    if not isinstance(cfg, dict):
        raise ValueError("sensor config must be an object")
    for sensor, patch in cfg.items():
        if sensor not in merged:
            raise ValueError(f"unknown sensor '{sensor}'")
        if not isinstance(patch, dict):
            raise ValueError(f"sensor '{sensor}' config must be an object")
        for key, val in patch.items():
            if key not in merged[sensor]:
                raise ValueError(f"unknown {sensor} parameter '{key}'")
            merged[sensor][key] = val
    for sensor in merged:
        c = merged[sensor]
        if c["fault"] not in FAULTS:
            raise ValueError(f"{sensor}.fault must be one of {sorted(FAULTS)}")
        # Ultrasonic has its own, tighter maxRange rule below.
        if "maxRange" in c and sensor != "ultrasonic" \
                and not (1.0 <= c["maxRange"] <= 300.0):
            raise ValueError(f"{sensor}.maxRange must be 1-300 m")
        for k in ("rangeSigma", "velocitySigma"):
            if k in c and not (0.0 <= c[k] <= 5.0):
                raise ValueError(f"{sensor}.{k} must be 0-5")
        # P11: dropout is a probability (was validated 0-5 by mistake;
        # values > 1 meant "always drop" — now 0-1).
        if "dropout" in c and not (0.0 <= c["dropout"] <= 1.0):
            raise ValueError(f"{sensor}.dropout must be 0-1")
        if "azimuthSigmaDeg" in c and not (0.0 <= c["azimuthSigmaDeg"] <= 10.0):
            raise ValueError(f"{sensor}.azimuthSigmaDeg must be 0-10 deg")
        if "angleSigmaDeg" in c and not (0.0 <= c["angleSigmaDeg"] <= 10.0):
            raise ValueError(f"{sensor}.angleSigmaDeg must be 0-10 deg")
        if "frameRateHz" in c and not (1.0 <= c["frameRateHz"] <= 500.0):
            raise ValueError(f"{sensor}.frameRateHz must be 1-500 Hz")
        if "fovDeg" in c and sensor == "radar" \
                and not (10.0 <= c["fovDeg"] <= 360.0):
            raise ValueError("radar.fovDeg must be 10-360")
        if "velocityResolution" in c \
                and not (0.0 <= c["velocityResolution"] <= 5.0):
            raise ValueError("radar.velocityResolution must be 0-5 m/s (0 = off)")
        if "distortion" in c and not (-1.0 <= c["distortion"] <= 1.0):
            raise ValueError("camera.distortion must be -1..1")
        if "resolutionPx" in c \
                and not (isinstance(c["resolutionPx"], int)
                         and 64 <= c["resolutionPx"] <= 8192):
            raise ValueError("camera.resolutionPx must be an integer 64-8192")
        if sensor == "gnss":
            if "positionSigma" in c and not (0.0 <= c["positionSigma"] <= 10.0):
                raise ValueError("gnss.positionSigma must be 0-10 m")
        if sensor == "imu":
            for k, lo, hi in (("accelSigma", 0.0, 5.0),
                              ("gyroSigmaDeg", 0.0, 10.0),
                              ("accelBias", -1.0, 1.0),
                              ("gyroBiasDeg", -10.0, 10.0)):
                if k in c and not (lo <= c[k] <= hi):
                    raise ValueError(f"imu.{k} must be {lo}..{hi}")
        if sensor == "ultrasonic":
            for k, lo, hi in (("maxRange", 0.2, 10.0),
                              ("fovDeg", 10.0, 180.0),
                              ("rangeSigma", 0.0, 5.0)):
                if k in c and not (lo <= c[k] <= hi):
                    raise ValueError(f"ultrasonic.{k} must be {lo}..{hi}")
    if not (1 <= merged["lidar"]["channels"] <= 128):
        raise ValueError("lidar.channels must be 1-128")
    if not (10.0 <= merged["lidar"]["fovDeg"] <= 360.0):
        raise ValueError("lidar.fovDeg must be 10-360")
    if not (10.0 <= merged["camera"]["fovDeg"] <= 360.0):
        raise ValueError("camera.fovDeg must be 10-360")
    return merged


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _ray_vs_box(ox: float, oy: float, dx: float, dy: float,
                cx: float, cy: float, yaw: float,
                half_len: float, half_wid: float) -> float | None:
    """Distance along ray (origin o, unit dir d) to an oriented box,
    or None if the ray misses. Slab test in the box's local frame."""
    # translate to box frame
    rx, ry = ox - cx, oy - cy
    c, s = math.cos(-yaw), math.sin(-yaw)
    lx, ly = rx * c - ry * s, rx * s + ry * c
    ldx, ldy = dx * c - dy * s, dx * s + dy * c
    t_min, t_max = 0.0, math.inf
    for origin, direction, half in ((lx, ldx, half_len), (ly, ldy, half_wid)):
        if abs(direction) < 1e-12:
            if abs(origin) > half:
                return None
        else:
            t1 = (-half - origin) / direction
            t2 = (half - origin) / direction
            if t1 > t2:
                t1, t2 = t2, t1
            t_min = max(t_min, t1)
            t_max = min(t_max, t2)
            if t_min > t_max:
                return None
    if t_max < 0:
        return None
    return t_min if t_min > 0 else 0.0


def _actor_state(actor: dict) -> dict:
    """Normalise an actor dict to the fields the sensors need."""
    return {
        "id": actor["id"],
        "x": float(actor["x"]), "y": float(actor["y"]),
        "yaw": float(actor.get("yawRad", math.radians(actor.get("yaw", 0.0)))),
        "length": float(actor.get("length", 4.62)),
        "width": float(actor.get("width", 1.86)),
        "vx": float(actor.get("vx", 0.0)), "vy": float(actor.get("vy", 0.0)),
    }


def _to_ego_frame(ego: dict, x: float, y: float) -> tuple[float, float]:
    """World point -> ego frame (x forward, y left)."""
    dx, dy = x - ego["x"], y - ego["y"]
    c, s = math.cos(-ego["yaw"]), math.sin(-ego["yaw"])
    return dx * c - dy * s, dx * s + dy * c


# ---------------------------------------------------------------------------
# Error statistics
# ---------------------------------------------------------------------------

def _error_stats(errors: list[float]) -> dict:
    if not errors:
        return {"count": 0, "mean": None, "max": None, "rmse": None}
    n = len(errors)
    mean = sum(errors) / n
    mx = max(errors)
    rmse = math.sqrt(sum(e * e for e in errors) / n)
    return {"count": n, "mean": round(mean, 4), "max": round(mx, 4),
            "rmse": round(rmse, 4)}


# ---------------------------------------------------------------------------
# Sensor suite
# ---------------------------------------------------------------------------

@dataclass
class SensorSuite:
    """Holds sensor config + the seeded RNG for noise."""

    config: dict = field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_SENSOR_CONFIG.items()})
    seed: int = 42

    def __post_init__(self):
        self.config = validate_sensor_config(self.config)
        self._rng = random.Random(self.seed)

    def set_config(self, cfg: dict) -> dict:
        self.config = validate_sensor_config(cfg)
        return self.config

    def reseed(self, seed: int):
        self.seed = seed
        self._rng = random.Random(seed)

    # -- ground truth --------------------------------------------------------
    def ground_truth(self, ego: dict, actors: list[dict]) -> list[dict]:
        truth = []
        evx, evy = ego.get("vx", 0.0), ego.get("vy", 0.0)
        for a in actors:
            st = _actor_state(a)
            lx, ly = _to_ego_frame(ego, st["x"], st["y"])
            rng = math.hypot(lx, ly)
            bearing = math.degrees(math.atan2(ly, lx))
            # radial velocity: relative velocity along ego->actor line
            ux, uy = (lx / rng, ly / rng) if rng > 1e-9 else (1.0, 0.0)
            rvx, rvy = st["vx"] - evx, st["vy"] - evy
            # relative velocity in ego frame
            c, s = math.cos(-ego["yaw"]), math.sin(-ego["yaw"])
            rvx_e, rvy_e = rvx * c - rvy * s, rvx * s + rvy * c
            radial = rvx_e * ux + rvy_e * uy
            truth.append({
                "actorId": st["id"], "range": round(rng, 4),
                "bearingDeg": round(bearing, 4),
                "radialVelocity": round(radial, 4),
                "yawDeg": round(math.degrees(st["yaw"]), 2),
                "xEgo": round(lx, 3), "yEgo": round(ly, 3),
            })
        return truth

    # -- LiDAR ----------------------------------------------------------------
    def scan_lidar(self, ego: dict, actors: list[dict],
                   sigma_mult: float = 1.0) -> dict:
        """sigma_mult: P11 rain/fog optical noise multiplier (see scan)."""
        cfg = self.config["lidar"]
        if cfg["fault"] in ("blocked", "failed"):
            return {"status": cfg["fault"], "points": [], "channels": cfg["channels"]}
        boxes = [_actor_state(a) for a in actors]
        points = []
        n = cfg["channels"]
        fov = math.radians(cfg["fovDeg"])
        for i in range(n):
            ang = -fov / 2 + fov * (i + 0.5) / n
            dx, dy = math.cos(ang), math.sin(ang)
            best = None
            for b in boxes:
                lx, ly = _to_ego_frame(ego, b["x"], b["y"])
                t = _ray_vs_box(0.0, 0.0, dx, dy, lx, ly,
                                b["yaw"] - ego["yaw"],
                                b["length"] / 2, b["width"] / 2)
                if t is not None and t <= cfg["maxRange"]:
                    if best is None or t < best[0]:
                        best = (t, b["id"])
            if best is None:
                continue
            if self._rng.random() < cfg["dropout"]:
                continue
            rng = best[0] + self._rng.gauss(0.0, cfg["rangeSigma"] * sigma_mult)
            rng = max(0.0, rng)
            points.append({
                "actorId": best[1], "angleDeg": round(math.degrees(ang), 3),
                "range": round(rng, 4),
                "x": round(rng * math.cos(ang), 3),
                "y": round(rng * math.sin(ang), 3),
            })
        return {"status": "ok", "points": points, "channels": n}

    # -- radar ------------------------------------------------------------------
    def scan_radar(self, ego: dict, actors: list[dict],
                   truth: list[dict]) -> dict:
        cfg = self.config["radar"]
        if cfg["fault"] in ("blocked", "failed"):
            return {"status": cfg["fault"], "detections": []}
        # P11: horizontal FOV (was unlimited) + radial-velocity quantisation.
        half_fov = cfg["fovDeg"] / 2
        res = cfg["velocityResolution"]
        detections = []
        for t in truth:
            if t["range"] > cfg["maxRange"]:
                continue
            if abs(t["bearingDeg"]) > half_fov:
                continue
            if self._rng.random() < cfg["dropout"]:
                continue
            rv_q = round(t["radialVelocity"] / res) * res if res > 0 else t["radialVelocity"]
            detections.append({
                "actorId": t["actorId"],
                "range": round(max(0.0, t["range"] + self._rng.gauss(0.0, cfg["rangeSigma"])), 4),
                "bearingDeg": round(t["bearingDeg"] + self._rng.gauss(0.0, cfg["azimuthSigmaDeg"]), 4),
                "radialVelocity": round(rv_q + self._rng.gauss(0.0, cfg["velocitySigma"]), 4),
            })
        return {"status": "ok", "detections": detections}

    # -- camera ------------------------------------------------------------------
    def scan_camera(self, ego: dict, actors: list[dict],
                    truth: list[dict], sigma_mult: float = 1.0) -> dict:
        cfg = self.config["camera"]
        if cfg["fault"] in ("blocked", "failed"):
            return {"status": cfg["fault"], "detections": []}
        half_fov = cfg["fovDeg"] / 2
        k1 = cfg.get("distortion", 0.0)
        detections = []
        for t in truth:
            if t["range"] > cfg["maxRange"]:
                continue
            if abs(t["bearingDeg"]) > half_fov:
                continue
            if self._rng.random() < cfg.get("dropout", 0.0):
                continue
            # P11: single-coefficient radial distortion (pinhole model):
            # bearing_meas = atan(tan(bearing) * (1 + k1 * tan(bearing)^2)).
            # k1 = 0 reproduces the undistorted bearing exactly.
            b_rad = math.radians(t["bearingDeg"])
            tan_b = math.tan(b_rad)
            b_dist = math.degrees(math.atan(tan_b * (1.0 + k1 * tan_b * tan_b)))
            detections.append({
                "actorId": t["actorId"],
                "range": round(max(0.0, t["range"] + self._rng.gauss(0.0, cfg["rangeSigma"] * sigma_mult)), 4),
                "bearingDeg": round(b_dist + self._rng.gauss(0.0, cfg["angleSigmaDeg"] * sigma_mult), 4),
            })
        return {"status": "ok", "detections": detections}

    # -- GNSS (P11) --------------------------------------------------------------
    def scan_gnss(self, ego: dict, sim_time: float = 0.0,
                  frame_id: int = 0) -> dict:
        """Position fix = ego pose + Gaussian horizontal noise."""
        cfg = self.config["gnss"]
        truth = {"x": round(float(ego["x"]), 4), "y": round(float(ego["y"]), 4)}
        out = {"status": cfg["fault"] if cfg["fault"] != "none" else "ok",
               "frameId": frame_id, "simTime": round(sim_time, 3),
               "positionTruth": truth, "position": None}
        if cfg["fault"] != "none":
            return out
        out["position"] = {
            "x": round(float(ego["x"]) + self._rng.gauss(0.0, cfg["positionSigma"]), 4),
            "y": round(float(ego["y"]) + self._rng.gauss(0.0, cfg["positionSigma"]), 4),
        }
        return out

    # -- IMU (P11) ---------------------------------------------------------------
    def scan_imu(self, ego: dict, sim_time: float = 0.0,
                 frame_id: int = 0) -> dict:
        """Longitudinal/lateral accel + yaw gyro from the ego state.

        Truth fields come from the ego dict: "accel" (longitudinal,
        m/s^2), "lateralAccel" (m/s^2), "yawRateDeg" (deg/s); missing
        fields default to 0. accelBias applies to the x axis,
        gyroBiasDeg to the z axis.
        """
        cfg = self.config["imu"]
        ax = float(ego.get("accel", 0.0))
        ay = float(ego.get("lateralAccel", 0.0))
        gz = float(ego.get("yawRateDeg", 0.0))
        truth_accel = {"x": round(ax, 4), "y": round(ay, 4)}
        truth_gyro = {"z": round(gz, 4)}
        out = {"status": cfg["fault"] if cfg["fault"] != "none" else "ok",
               "frameId": frame_id, "simTime": round(sim_time, 3),
               "accelTruth": truth_accel, "gyroTruth": truth_gyro,
               "accel": None, "gyro": None}
        if cfg["fault"] != "none":
            return out
        ax_m = ax + float(cfg.get("accelBias", 0.0)) \
            + self._rng.gauss(0.0, cfg["accelSigma"])
        ay_m = ay + self._rng.gauss(0.0, cfg["accelSigma"])
        gz_m = gz + float(cfg.get("gyroBiasDeg", 0.0)) \
            + self._rng.gauss(0.0, cfg["gyroSigmaDeg"])
        out["accel"] = {"x": round(ax_m, 4), "y": round(ay_m, 4)}
        out["gyro"] = {"z": round(gz_m, 4)}
        return out

    # -- ultrasonic (P11) --------------------------------------------------------
    def scan_ultrasonic(self, ego: dict, actors: list[dict],
                        sim_time: float = 0.0, frame_id: int = 0) -> dict:
        """Nearest obstacle inside max range and the FOV.

        For each actor inside the FOV, a ray is cast from the ego toward
        the actor centre and the box surface distance is measured (same
        slab test as the LiDAR); the nearest surface wins. Distance is
        to the surface, not to the centre.
        """
        cfg = self.config["ultrasonic"]
        out = {"status": cfg["fault"] if cfg["fault"] != "none" else "ok",
               "frameId": frame_id, "simTime": round(sim_time, 3),
               "distance": None, "actorId": None, "truthDistance": None}
        half_fov = cfg["fovDeg"] / 2
        best = None
        for a in actors:
            st = _actor_state(a)
            fwd, lat = _to_ego_frame(ego, st["x"], st["y"])
            rng = math.hypot(fwd, lat)
            if rng > cfg["maxRange"]:
                continue
            if abs(math.degrees(math.atan2(lat, fwd))) > half_fov:
                continue
            # Ray toward the actor centre; surface distance wins.
            ux, uy = (fwd / rng, lat / rng) if rng > 1e-9 else (1.0, 0.0)
            # _ray_vs_box works in the ego frame: ego at origin, ray dir u.
            t = _ray_vs_box(0.0, 0.0, ux, uy, fwd, lat,
                            st["yaw"] - ego["yaw"],
                            st["length"] / 2, st["width"] / 2)
            if t is None or t > cfg["maxRange"]:
                continue
            if best is None or t < best[0]:
                best = (t, st["id"])
        if best is None:
            return out
        out["truthDistance"] = round(best[0], 4)
        out["actorId"] = best[1]
        if cfg["fault"] != "none":
            return out
        if self._rng.random() < cfg.get("dropout", 0.0):
            return out
        out["distance"] = round(
            max(0.0, best[0] + self._rng.gauss(0.0, cfg["rangeSigma"])), 4)
        return out

    # -- full scan ---------------------------------------------------------------
    def scan(self, ego: dict, actors: list[dict],
             sim_time: float = 0.0, frame_id: int = 0,
             env: dict | None = None) -> dict:
        """Full scan of all sensors. env (optional) carries P10 rain/fog
        intensities; they scale the optical (LiDAR/camera) noise sigma
        via optical_noise_multiplier (P11, assumptions A79)."""
        mult = 1.0
        if env:
            mult = optical_noise_multiplier(env.get("rain", 0.0),
                                            env.get("fog", 0.0))
        truth = self.ground_truth(ego, actors)
        lidar = self.scan_lidar(ego, actors, sigma_mult=mult)
        radar = self.scan_radar(ego, actors, truth)
        camera = self.scan_camera(ego, actors, truth, sigma_mult=mult)
        gnss = self.scan_gnss(ego, sim_time, frame_id)
        imu = self.scan_imu(ego, sim_time, frame_id)
        ultrasonic = self.scan_ultrasonic(ego, actors, sim_time, frame_id)
        truth_by_id = {t["actorId"]: t for t in truth}
        range_err, bearing_err, vel_err = [], [], []
        for d in radar["detections"]:
            t = truth_by_id.get(d["actorId"])
            if t is None:
                continue
            range_err.append(abs(d["range"] - t["range"]))
            bearing_err.append(abs(d["bearingDeg"] - t["bearingDeg"]))
            vel_err.append(abs(d["radialVelocity"] - t["radialVelocity"]))
        cam_range_err, cam_bearing_err = [], []
        for d in camera["detections"]:
            t = truth_by_id.get(d["actorId"])
            if t is None:
                continue
            cam_range_err.append(abs(d["range"] - t["range"]))
            cam_bearing_err.append(abs(d["bearingDeg"] - t["bearingDeg"]))
        lidar_range_err = self._lidar_range_errors(ego, actors, lidar["points"])
        gnss_err = []
        if gnss["status"] == "ok" and gnss["position"] is not None:
            gnss_err.append(math.hypot(
                gnss["position"]["x"] - gnss["positionTruth"]["x"],
                gnss["position"]["y"] - gnss["positionTruth"]["y"]))
        imu_accel_err, imu_gyro_err = [], []
        if imu["status"] == "ok" and imu["accel"] is not None:
            imu_accel_err.append(math.sqrt(
                ((imu["accel"]["x"] - imu["accelTruth"]["x"]) ** 2
                 + (imu["accel"]["y"] - imu["accelTruth"]["y"]) ** 2) / 2))
            imu_gyro_err.append(abs(imu["gyro"]["z"] - imu["gyroTruth"]["z"]))
        ultrasonic_err = []
        if ultrasonic["status"] == "ok" and ultrasonic["distance"] is not None:
            ultrasonic_err.append(
                abs(ultrasonic["distance"] - ultrasonic["truthDistance"]))
        return {
            "frameId": frame_id, "simTime": round(sim_time, 3),
            "truth": truth,
            "lidar": lidar, "radar": radar, "camera": camera,
            "gnss": gnss, "imu": imu, "ultrasonic": ultrasonic,
            "errorStats": {
                "lidarRange": _error_stats(lidar_range_err),
                "radarRange": _error_stats(range_err),
                "radarBearingDeg": _error_stats(bearing_err),
                "radarRadialVelocity": _error_stats(vel_err),
                "cameraRange": _error_stats(cam_range_err),
                "cameraBearingDeg": _error_stats(cam_bearing_err),
                "gnssPosition": _error_stats(gnss_err),
                "imuAccel": _error_stats(imu_accel_err),
                "imuGyroDeg": _error_stats(imu_gyro_err),
                "ultrasonicRange": _error_stats(ultrasonic_err),
            },
        }

    def _lidar_range_errors(self, ego: dict, actors: list[dict],
                            points: list[dict]) -> list[float]:
        """|measured range - true surface range| per LiDAR point."""
        boxes = [_actor_state(a) for a in actors]
        errs = []
        for p in points:
            ang = math.radians(p["angleDeg"])
            dx, dy = math.cos(ang), math.sin(ang)
            best = None
            for b in boxes:
                lx, ly = _to_ego_frame(ego, b["x"], b["y"])
                t = _ray_vs_box(0.0, 0.0, dx, dy, lx, ly,
                                b["yaw"] - ego["yaw"],
                                b["length"] / 2, b["width"] / 2)
                if t is not None and (best is None or t < best):
                    best = t
            if best is not None:
                errs.append(abs(p["range"] - best))
        return errs
