"""Management catalog constants (extracted verbatim from main).

main re-exports every name; no behavior change.
"""

VEHICLE_MODEL_IDS = (
    "ferrari-488", "tesla-model3", "sedan", "suv", "van", "bus",
    "carla-vehicle", "nissan-patrol",
)
VEHICLE_MODEL_INFO: dict[str, dict] = {
    "nissan-patrol": {"label": "Nissan Patrol（自车 SUV）", "role": "ego",
                      "engine": "carla", "lengthM": None, "widthM": None, "realModel": True},
    "ferrari-488": {"label": "Ferrari 488（自车）", "role": "ego",
                    "engine": None, "lengthM": 4.62, "widthM": 2.3,
                    "realModel": True, "note": "仅用于场景编辑预览"},
    "tesla-model3": {"label": "Tesla Model 3（自车）", "role": "ego",
                     "engine": "carla", "lengthM": 4.69, "widthM": 1.85,
                     "realModel": True},
    "sedan": {"label": "轿车", "role": "traffic", "engine": None,
              "lengthM": 4.62, "widthM": 1.86, "realModel": True, "note": "仅用于场景编辑预览"},
    "suv": {"label": "SUV", "role": "traffic", "engine": None,
            "lengthM": 4.75, "widthM": 1.9, "realModel": True, "note": "仅用于场景编辑预览"},
    "van": {"label": "厢式货车", "role": "traffic", "engine": None,
            "lengthM": 5.1, "widthM": 2.0, "realModel": True, "note": "仅用于场景编辑预览"},
    "bus": {"label": "公交车", "role": "traffic", "engine": None,
            "lengthM": 9.2, "widthM": 2.5, "realModel": False,
            "note": "仅用于场景编辑预览，使用程序化模型"},
    "carla-vehicle": {"label": "CARLA 车辆库", "role": "traffic",
                      "engine": "carla", "lengthM": None, "widthM": None,
                      "realModel": True, "note": "尺寸由 CARLA 蓝图决定"},
}
SENSOR_TYPES = ("camera", "lidar", "radar", "gnss", "imu", "ultrasonic")
SENSOR_CAPABILITY_MAP: dict[str, dict] = {
    "camera": {"carla": "supported", "note": "原生 RGB 相机"},
    "lidar": {"carla": "supported", "note": "原生 LiDAR 点云"},
    "radar": {"carla": "supported", "note": "原生毫米波雷达"},
    "gnss": {"carla": "supported", "note": "原生 GNSS 遥测"},
    "imu": {"carla": "supported", "note": "原生 IMU 遥测"},
    "ultrasonic": {"carla": "partial", "note": "原生几何射线近距检测"},
}
RESOURCE_TYPES = ("vehicle", "sensor", "environment")
RESOURCE_CONFIG_KEYS: dict[str, set[str]] = {
    "vehicle": {"model", "role", "dynamics", "notes", "physicsProfile", "nativePhysics"},
    "sensor": {"sensorType", "params", "mount"},
    "environment": {"weather", "friction", "rain", "fog", "snow",
                    "roadState", "clockTime", "lighting", "timeOfDay"},
}
DYNAMICS_PARAM_KEYS = {
    "massKg", "wheelbaseM", "lfM", "lrM", "corneringStiffnessNPerRad",
    "corneringStiffnessFrontNPerRad", "corneringStiffnessRearNPerRad",
    "cgHeightM", "maxEngineForceN", "maxBrakeForceN", "topSpeedMps",
    "maxDecelMps2", "dynamicsModel",
}
ALGORITHM_TYPES = ("perception", "planning", "control", "end_to_end", "other")
ALGORITHM_PROTOCOLS = ("http", "grpc", "ros2", "mcp", "process", "none")
# Health is honest by construction (§8): a protocol option is not a
# connection. "contract_valid" means the declared contract passed
# structural validation — the algorithm is still NOT connected.
ALGORITHM_HEALTHS = ("unverified", "not_connected", "contract_valid", "failed")
CONTRACT_FIELD_TYPES = ("string", "number", "integer", "boolean", "array", "object")
PLAN_STATUSES = ("draft", "active", "archived")
# Task stored statuses; the effective status is derived from the Runs
# on read (see _task_derived_status).
TASK_STORED_STATUSES = ("draft", "submitted", "running", "paused",
                        "completed", "failed", "cancelled")
TASK_DERIVED_STATUSES = TASK_STORED_STATUSES + ("incomplete",)
USER_ROLES = ("admin", "operator", "viewer")
RESOURCE_HISTORY_LIMIT = 20
AUDIT_MEMORY_LIMIT = 1000
