#!/usr/bin/env python3
"""Run the stage-7 CARLA import/readback gate on a GPU workstation.

The script is intentionally a foreground verifier.  It never starts CARLA,
creates a Run, changes world settings, or claims production acceptance.  A
failed spawn/readback always destroys actors created by this invocation.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any
from zipfile import ZipFile
import xml.etree.ElementTree as ET


def _module_path() -> None:
    api = Path(__file__).resolve().parents[1] / "api"
    if str(api) not in sys.path:
        sys.path.insert(0, str(api))


def _check(name: str, passed: bool, detail: str = "") -> dict[str, Any]:
    return {"name": name, "status": "PASS" if passed else "FAIL", "detail": detail}


def _number(value: str | None, name: str) -> float:
    try:
        result = float(value or "")
    except ValueError as exc:
        raise ValueError(f"{name} 不是数字") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} 不是有限数字")
    return result


def verify(args: argparse.Namespace) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    spawned: list[Any] = []
    world = None
    report: dict[str, Any] = {"contract": "aw-hil.scene-import/1", "engineVerified": False,
                              "productionAccepted": False, "checks": checks}
    try:
        _module_path()
        from app.authoring_import import validate_import_bundle

        bundle = Path(args.bundle).read_bytes()
        plan = validate_import_bundle(bundle)
        report.update({"scenarioId": plan["scenarioId"], "scenarioVersionId": plan["scenarioVersionId"],
                       "importStatus": plan["status"], "xoscSha256": plan["xoscSha256"]})
        checks.append(_check("offline-bundle-admission", True, "ZIP、成员摘要和 XOSC 子集通过"))
        with ZipFile(args.bundle) as archive:
            xosc = ET.fromstring(archive.read("scene.xosc"))
            road_bytes = archive.read(plan["roadPath"]) if plan.get("roadPath") in archive.namelist() else None
        blueprint_map: dict[str, str] = {}
        if args.blueprint_map:
            blueprint_map = json.loads(Path(args.blueprint_map).read_text(encoding="utf-8"))
            if not isinstance(blueprint_map, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in blueprint_map.items()):
                raise ValueError("blueprint-map 必须是字符串到字符串的 JSON 对象")
        try:
            import carla  # type: ignore
        except Exception as exc:
            checks.append(_check("carla-client", False, f"CARLA Python API 不可用：{exc}"))
            report["error"] = "carla_client_unavailable"
            return report
        client = carla.Client(args.host, args.port)
        client.set_timeout(args.timeout)
        world = client.get_world()
        checks.append(_check("carla-connect", world is not None, f"{args.host}:{args.port}"))
        if world is None:
            return report
        if road_bytes is not None:
            try:
                client.generate_opendrive_world(road_bytes.decode("utf-8"))
                world = client.get_world()
                checks.append(_check("road-load", world is not None, "generate_opendrive_world"))
            except Exception as exc:
                checks.append(_check("road-load", False, str(exc)))
                return report
        library = world.get_blueprint_library()
        entities = xosc.find("Entities")
        if entities is None:
            raise ValueError("XOSC 缺少 Entities")
        for entity in entities.findall("ScenarioObject"):
            name = entity.get("name", "")
            props = {row.get("name"): row.get("value", "") for row in entity.findall("./Properties/Property")}
            actor_id = props.get("aw-hil.sourceActorId", name)
            obj = next((child for child in entity if child.tag in {"Vehicle", "Pedestrian", "MiscObject"}), None)
            if obj is None:
                raise ValueError(f"实体 {name} 缺少模型")
            blueprint_id = obj.get("name") if obj.tag == "Vehicle" else blueprint_map.get(actor_id) or blueprint_map.get(name)
            if not blueprint_id:
                raise ValueError(f"实体 {name} 缺少明确蓝图映射")
            try:
                blueprint = library.find(blueprint_id)
            except Exception as exc:
                raise ValueError(f"实体 {name} 蓝图查询失败：{exc}") from exc
            if blueprint is None:
                raise ValueError(f"实体 {name} 蓝图不存在：{blueprint_id}")
            position = entity.find(".//WorldPosition")
            if position is None:
                raise ValueError(f"实体 {name} 缺少 WorldPosition")
            transform = carla.Transform(
                carla.Location(_number(position.get("x"), f"{name}.x"), _number(position.get("y"), f"{name}.y"), _number(position.get("z"), f"{name}.z")),
                carla.Rotation(yaw=math.degrees(_number(position.get("h"), f"{name}.h"))),
            )
            actor = world.try_spawn_actor(blueprint, transform)
            if actor is None:
                raise RuntimeError(f"实体 {name} 生成失败")
            spawned.append((name, actor, transform))
            checks.append(_check(f"spawn:{name}", True, f"actorId={actor.id}"))
        for name, actor, expected in spawned:
            actual = actor.get_transform()
            tolerance = args.tolerance
            position_ok = all(abs(getattr(actual.location, key) - getattr(expected.location, key)) <= tolerance for key in ("x", "y", "z"))
            yaw_delta = abs((actual.rotation.yaw - expected.rotation.yaw + 180) % 360 - 180)
            passed = position_ok and yaw_delta <= args.yaw_tolerance
            checks.append(_check(f"readback:{name}", passed, f"positionDelta={max(abs(getattr(actual.location, key) - getattr(expected.location, key)) for key in ('x','y','z')):.6g}, yawDelta={yaw_delta:.6g}"))
        report["engineVerified"] = all(row["status"] == "PASS" for row in checks)
    except Exception as exc:
        report["error"] = str(exc)
        checks.append(_check("import-run", False, str(exc)))
    finally:
        cleanup_ok = True
        for name, actor, _ in reversed(spawned):
            try:
                if actor.is_alive:
                    actor.destroy()
                if actor.is_alive:
                    cleanup_ok = False
            except Exception as exc:
                cleanup_ok = False
                checks.append(_check(f"cleanup:{name}", False, str(exc)))
        checks.append(_check("cleanup", cleanup_ok, "本次导入生成的 Actor 已销毁" if cleanup_ok else "仍有 Actor 未确认销毁"))
        report["cleanupVerified"] = cleanup_ok
        report["engineVerified"] = bool(report.get("engineVerified")) and cleanup_ok
        report["productionAccepted"] = False
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=2000, type=int)
    parser.add_argument("--timeout", default=30.0, type=float)
    parser.add_argument("--tolerance", default=0.05, type=float)
    parser.add_argument("--yaw-tolerance", default=1.0, type=float)
    parser.add_argument("--blueprint-map", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = verify(args)
    raw = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        args.report.write_text(raw, encoding="utf-8")
    print(raw, end="")
    return 0 if result.get("engineVerified") is True and result.get("cleanupVerified") is True else 2


if __name__ == "__main__":
    raise SystemExit(main())

