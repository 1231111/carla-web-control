# StandardVehicleDefinition/1

`StandardVehicleDefinition/1` is an optional, versioned export description on a vehicle `ActorAsset`. It supplies the source-backed fields required to describe an OpenSCENARIO 1.0 `Vehicle`; it does not alter CARLA physics and does not claim an engine import or calibration.

The definition is present only when every required field has a traceable value. Older assets omit `standardDefinition` entirely and retain their original canonical document and SHA-256.

```json
{
  "schemaVersion": "aw-hil.standard-vehicle-definition/1",
  "modelSha256": "<ActorAsset.source.sha256>",
  "vehicleCategory": "car",
  "referenceFrame": {
    "unit": "m", "handedness": "right", "forward": "+X", "left": "+Y", "up": "+Z",
    "origin": "documented vehicle reference origin"
  },
  "modelToVehicle": {
    "translationM": {"x": 0, "y": 0, "z": 0},
    "rotationDeg": {"x": 0, "y": 0, "z": 0},
    "rotationOrder": "XYZ"
  },
  "boundingBox": {
    "center": {"x": 0, "y": 0, "z": 0},
    "dimensions": {"lengthM": 4, "widthM": 2, "heightM": 1.5}
  },
  "axles": {
    "front": {"positionX": 1.4, "positionZ": 0.3, "trackWidth": 1.6, "wheelDiameter": 0.7, "maxSteeringRad": 0.55},
    "rear": {"positionX": -1.4, "positionZ": 0.3, "trackWidth": 1.6, "wheelDiameter": 0.7, "maxSteeringRad": 0}
  },
  "performance": {"maxSpeedMps": 40, "maxAccelerationMps2": 4, "maxDecelerationMps2": 8},
  "sources": {
    "coordinates": {"kind": "blender-report", "reference": "...", "sourceSha256": "..."},
    "boundingBox": {"kind": "blender-report", "reference": "...", "sourceSha256": "..."},
    "axles": {"kind": "measured", "reference": "...", "sourceSha256": "..."},
    "performance": {"kind": "manufacturer", "reference": "...", "sourceSha256": "..."}
  }
}
```

`modelToVehicle.rotationOrder` is fixed to `XYZ` and means extrinsic rotations applied in X, then Y, then Z order. Translation is expressed in the vehicle frame. The frame is right-handed, with +X forward, +Y left and +Z up; the origin description is mandatory and is not inferred from a mesh center.

`positionX` is measured on that vehicle frame, so the front axle must be strictly ahead of the rear axle. All lengths are metres, steering is radians, performance is metres per second or metres per second squared. Values are finite and bounded by the schema; no field receives a default vehicle value.

The ten axle values and three performance values require their own `sources` entries. A Blender report may support geometry derivation only when its coordinate-frame evidence is bound to the same model SHA. A native readback may support exact values only when its engine, world, Actor and frame identity are retained. `native-dynamics/2` alone is sparse and cannot fill missing standard-definition fields.

`productionAccepted=false` remains in force. This contract is an export description and is not evidence of XOSC compilation, CARLA Actor creation, collision import or vehicle-dynamics calibration.
