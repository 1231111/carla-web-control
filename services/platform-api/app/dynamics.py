"""Vehicle dynamics — 3-DOF bicycle model (Phase 4 precision upgrade).

Replaces the ego vehicle's kinematic pure-pursuit update with a real
dynamics model when ``dynamics_model="bicycle"`` is selected. The old
kinematic model is kept as the default (``dynamics_model="kinematic"``)
so existing runs and soak results are unchanged.

Model (linear tyre, load-transfer approximation):
- States: x, y, yaw, vx (longitudinal, body frame), vy (lateral),
  r (yaw rate). Slip angle beta = atan2(vy, vx); lateral acceleration
  and yaw rate are outputs.
- Front/rear slip angles:
    alpha_f = delta - atan2(vy + lf*r, vx)
    alpha_r = -atan2(vy - lr*r, vx)
  Lateral tyre forces Fyf = Cf * alpha_f, Fyr = Cr * alpha_r, each
  saturated at mu * Fz (friction circle, per-axle).
- Longitudinal load transfer (approximation, h_cg = 0.55 m):
    dFz = m * ax * h_cg / L  (front axle loses dFz under acceleration)
  Lateral load transfer is reported in the axle loads but does not
  change the linear cornering stiffness (documented limitation).
- Equations of motion (body frame):
    vx_dot = (Fx - Fyf*sin(delta))/m + vy*r
    vy_dot = (Fyf*cos(delta) + Fyr)/m - vx*r
    r_dot  = (lf*Fyf*cos(delta) - lr*Fyr) / Iz
    x_dot  = vx*cos(yaw) - vy*sin(yaw)
    y_dot  = vx*sin(yaw) + vy*cos(yaw)
    yaw_dot = r
- Integration: the 50 ms main step is split into 1 ms substeps
  (semi-implicit Euler), as required by the Phase 4 task.
- Longitudinal force: throttle -> engine force (falls off with speed),
  brake -> braking force; total longitudinal acceleration is capped at
  mu * g * 0.8, the same braking limit the rest of the sim uses
  (``DemoSimulation.max_decel``), so braking distance follows the
  v^2 / (2 * mu * g * 0.8) law.

Analytic reference used for verification:
- Steady-state yaw gain (small angles, no saturation):
    r_ss / delta = (vx / L) / (1 + K_us * vx^2 / (g * L))
  with understeer gradient K_us = (Wf/Cf - Wr/Cr), Wf = m*g*lr/L,
  Wr = m*g*lf/L. ``steady_state_yaw_gain(vx)`` implements this; the
  test asserts the simulated yaw rate converges to it within 5%.

This is a 3-DOF model, NOT the 14-DOF Pacejka model from the
technical-solution document — that remains out of scope (see
docs/assumptions.md A13).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

GRAVITY = 9.81


@dataclass
class BicycleParams:
    """Configurable vehicle parameters (spec §2.4: mass, wheelbase,
    tyre and powertrain parameters are configurable)."""

    mass: float = 1500.0          # kg
    inertia_z: float = 2500.0     # kg*m^2 yaw inertia
    wheelbase: float = 2.8        # m (lf + lr, matches EGO_WHEELBASE)
    lf: float = 1.2               # m, CG to front axle
    lr: float = 1.6               # m, CG to rear axle
    cornering_front: float = 80000.0   # N/rad, linear tyre stiffness
    cornering_rear: float = 80000.0    # N/rad
    max_engine_force: float = 8000.0   # N at standstill
    max_brake_force: float = 12000.0   # N at full brake
    drag_coeff: float = 0.4       # N/(m/s)^2, aerodynamic drag
    rolling_resistance: float = 0.015   # coefficient
    cg_height: float = 0.55       # m, for longitudinal load transfer
    max_steer_rad: float = 0.55   # rad at the road wheels
    top_speed: float = 30.0       # m/s, engine force falls to 0 here

    def axle_loads(self, ax: float) -> tuple[float, float]:
        """(front, rear) static+longitudinal-transfer axle loads in N."""
        w = self.mass * GRAVITY
        fz_f = w * self.lr / self.wheelbase
        fz_r = w * self.lf / self.wheelbase
        d_fz = self.mass * ax * self.cg_height / self.wheelbase
        return fz_f - d_fz, fz_r + d_fz


@dataclass
class BicycleState:
    x: float = 0.0
    y: float = 0.0
    yaw: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    yaw_rate: float = 0.0
    steer: float = 0.0           # road-wheel steer angle, rad
    throttle: float = 0.0        # 0..1
    brake: float = 0.0           # 0..1
    accel_long: float = 0.0      # m/s^2, last substep
    accel_lat: float = 0.0       # m/s^2, last substep

    @property
    def speed(self) -> float:
        return math.hypot(self.vx, self.vy)

    @property
    def slip_angle(self) -> float:
        """Body slip angle beta (rad)."""
        if abs(self.vx) < 1e-6 and abs(self.vy) < 1e-6:
            return 0.0
        return math.atan2(self.vy, self.vx)


class BicycleModel:
    """3-DOF bicycle model with 1 ms substeps inside a 50 ms main step."""

    SUBSTEP = 0.001   # 1 ms

    def __init__(self, params: BicycleParams | None = None,
                 state: BicycleState | None = None):
        self.p = params or BicycleParams()
        self.s = state or BicycleState()

    # -- analytic reference -------------------------------------------------
    def steady_state_yaw_gain(self, vx: float) -> float:
        """r_ss / delta (1/s) at speed vx, small angles, no saturation."""
        p = self.p
        w = p.mass * GRAVITY
        wf = w * p.lr / p.wheelbase
        wr = w * p.lf / p.wheelbase
        k_us = wf / p.cornering_front - wr / p.cornering_rear
        return (vx / p.wheelbase) / (1.0 + k_us * vx * vx / (GRAVITY * p.wheelbase))

    # -- one 1 ms substep ----------------------------------------------------
    def _substep(self, dt: float, mu: float):
        p, s = self.p, self.s
        vx = s.vx if abs(s.vx) > 0.05 else (0.05 if s.vx >= 0 else -0.05)
        # tyre slip angles
        alpha_f = s.steer - math.atan2(s.vy + p.lf * s.yaw_rate, vx)
        alpha_r = -math.atan2(s.vy - p.lr * s.yaw_rate, vx)
        # longitudinal force first (needed for load transfer estimate)
        f_engine = s.throttle * p.max_engine_force * max(0.0, 1.0 - s.vx / p.top_speed)
        f_brake = -s.brake * p.max_brake_force
        f_drag = -p.drag_coeff * s.vx * abs(s.vx)
        f_roll = -p.rolling_resistance * p.mass * GRAVITY * (1.0 if s.vx >= 0 else -1.0)
        fx = f_engine + f_brake + f_drag + f_roll
        ax_est = fx / p.mass
        fz_f, fz_r = p.axle_loads(ax_est)
        # lateral tyre forces, saturated at mu * Fz (friction circle)
        fy_f = p.cornering_front * alpha_f
        fy_r = p.cornering_rear * alpha_r
        fy_f = max(-mu * fz_f, min(mu * fz_f, fy_f))
        fy_r = max(-mu * fz_r, min(mu * fz_r, fy_r))
        # cap total longitudinal acceleration at mu*g*0.8 (sim-wide rule)
        a_max = mu * GRAVITY * 0.8
        ax = (fx - fy_f * math.sin(s.steer)) / p.mass + s.vy * s.yaw_rate
        ax = max(-a_max, min(a_max, ax))
        ay = (fy_f * math.cos(s.steer) + fy_r) / p.mass - s.vx * s.yaw_rate
        r_dot = (p.lf * fy_f * math.cos(s.steer) - p.lr * fy_r) / p.inertia_z
        # semi-implicit Euler
        s.vx += ax * dt
        s.vy += ay * dt
        s.yaw_rate += r_dot * dt
        s.yaw += s.yaw_rate * dt
        s.x += (s.vx * math.cos(s.yaw) - s.vy * math.sin(s.yaw)) * dt
        s.y += (s.vx * math.sin(s.yaw) + s.vy * math.cos(s.yaw)) * dt
        # normalise yaw to (-pi, pi]
        while s.yaw > math.pi:
            s.yaw -= 2 * math.pi
        while s.yaw <= -math.pi:
            s.yaw += 2 * math.pi
        s.accel_long = ax
        s.accel_lat = ay

    # -- main step ------------------------------------------------------------
    def step(self, steer_rad: float, throttle: float, brake: float,
             dt: float = 0.05, mu: float = 0.8) -> BicycleState:
        """Advance ``dt`` seconds in 1 ms substeps."""
        s = self.s
        s.steer = max(-self.p.max_steer_rad,
                      min(self.p.max_steer_rad, steer_rad))
        s.throttle = max(0.0, min(1.0, throttle))
        s.brake = max(0.0, min(1.0, brake))
        n = max(1, int(round(dt / self.SUBSTEP)))
        h = dt / n
        for _ in range(n):
            self._substep(h, mu)
        if s.vx < 0.0 and s.throttle == 0.0:
            # no reverse in this demo: clamp at standstill
            s.vx = 0.0
        return s

    def to_dict(self) -> dict:
        s = self.s
        return {
            "x": round(s.x, 3), "y": round(s.y, 3),
            "yawDeg": round(math.degrees(s.yaw), 2),
            "vx": round(s.vx, 3), "vy": round(s.vy, 3),
            "speed": round(s.speed, 3),
            "yawRateDeg": round(math.degrees(s.yaw_rate), 3),
            "slipAngleDeg": round(math.degrees(s.slip_angle), 3),
            "accelLong": round(s.accel_long, 3),
            "accelLat": round(s.accel_lat, 3),
            "steerDeg": round(math.degrees(s.steer), 2),
        }
