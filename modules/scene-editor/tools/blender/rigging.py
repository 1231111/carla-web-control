"""Bind actual articulated geometry and verify poses against evaluated vertex motion."""
from __future__ import annotations

import math

import bpy
import numpy as np
from mathutils import Matrix, Vector

from geometry import positions, require, vec


VEHICLE_ROLES = {"doorLeft", "doorRight", "hood", "hatch", "wheelFL", "wheelFR",
                 "wheelRL", "wheelRR", "steerFL", "steerFR", "steeringWheel"}


def rotate_axis(value):
    require(value in ("X", "Y", "Z"), "未知旋转轴")
    return Vector(tuple(float(axis == value) for axis in "XYZ"))


def check_axle(obj, transform, pivot, axis, role):
    # Fit the disk plane to the actual tyre or steering rim. A motion probe
    # alone cannot distinguish an axial spin from rotating a wheel edge-on.
    points = np.asarray([tuple(transform @ v.co) for v in obj.data.vertices])
    require(len(points) >= 3 and np.isfinite(points).all(), "轮盘参考面缺失：" + role)
    values, axes = np.linalg.eigh(np.cov(points.T))
    require(values[1] > max(values[0], 1e-10), "无法识别轮盘轴向：" + role)
    agreement = abs(float(axes[:, 0] @ np.asarray(axis)))
    centered = points - np.asarray(pivot)
    radial = centered - np.outer(centered @ np.asarray(axis), np.asarray(axis))
    require(agreement >= math.cos(math.radians(5)), "转轴与轮盘法线不一致：" + role)
    require(np.all(radial.min(0) <= 0) and np.all(radial.max(0) >= 0), "转轴未穿过轮盘：" + role)
    return {"mesh": obj.name, "normalAgreement": agreement}


def add_rig(objects, spec):
    parts = spec["parts"]
    require(set(parts) == VEHICLE_ROLES, "车轮、转向、左右门、前盖、后舱盖映射不完整")
    require(not any(o.type == "ARMATURE" for o in bpy.context.scene.objects),
            "车体需为独立刚性分件，不能覆盖原有骨架")
    anchor = spec["anchor"]
    require(anchor in objects, "车体主网格不存在")
    assigned, pivots, axes = {}, {}, {}
    for role, part in parts.items():
        pivot = bpy.context.scene.objects.get(part["pivot"])
        require(pivot is not None, "缺少枢轴：" + role)
        require(isinstance(part["meshes"], list), "可动网格需要显式数组：" + role)
        members = part["meshes"]
        require(members and all(name in objects for name in members), "缺少实际可动网格：" + role)
        for name in members:
            require(name not in assigned and name != anchor, f"重复或非法的部件绑定：{name}")
            assigned[name] = role
        pivots[role] = pivot.matrix_world.translation.copy()
        axis = rotate_axis(part["axis"])
        if role.startswith("steerF"):
            axes[role] = axis
        else:
            axes[role] = (pivot.matrix_world.to_3x3() @ axis).normalized()
    for side in ("FL", "FR"):
        wheel, steer = "wheel" + side, "steer" + side
        require(parts[wheel].get("parent") == steer, "前轮缺少转向父骨")
        require((pivots[wheel]-pivots[steer]).length < 1e-4, "前轮转向与轮轴枢轴不一致")
        require(abs(axes[wheel].dot(axes[steer])) < 1e-3, "转向与轮轴不垂直")
    for wheel in ("wheelFL", "wheelFR", "wheelRL", "wheelRR"):
        require(all((pivots[wheel] - p).length > 1e-4 for name, p in pivots.items()
                    if name.startswith("wheel") and name != wheel), "车轮轴心重合")

    transforms = {name: obj.matrix_world.copy() for name, obj in objects.items()}
    for role in ("steerFL", "steerFR"):
        angle = parts[role].get("recenterDeg", 0)
        require(type(angle) in (int, float) and abs(angle) <= 90, "前轮回正角度无效")
        rotation = Matrix.Rotation(math.radians(angle), 4, axes[role])
        pivot = Matrix.Translation(pivots[role])
        for name, owner in assigned.items():
            if owner == role or parts[owner].get("parent") == role:
                transforms[name] = pivot @ rotation @ pivot.inverted() @ transforms[name]
        child = "wheel" + role[-2:]
        axes[child] = rotation.to_3x3() @ axes[child]
    axes_checked = {}
    for role in ("wheelFL", "wheelFR", "wheelRL", "wheelRR", "steeringWheel"):
        witness = parts[role].get("axisPlaneMesh")
        require(witness in parts[role]["meshes"], "轮盘参考网格必须属于对应部件：" + role)
        if role != "steeringWheel":
            require(abs(axes[role].x) >= math.cos(math.radians(5)), "车轮未正确回正：" + role)
        axes_checked[role] = check_axle(objects[witness], transforms[witness], pivots[role], axes[role], role)
    for name, obj in objects.items():
        obj.parent = None
        obj.data = obj.data.copy()
        obj.data.transform(transforms[name])
        obj.matrix_world = Matrix.Identity(4)

    # Empty source pivots have been baked into the rest axes. Keeping them
    # parented to skinned nodes causes GLB to split the anchor into two nodes.
    for obj in list(bpy.context.scene.objects):
        if obj.type == "EMPTY":
            bpy.data.objects.remove(obj, do_unlink=True)

    arm = bpy.data.armatures.new("vehicle_skeleton")
    rig = bpy.data.objects.new("vehicle_rig", arm)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    root = arm.edit_bones.new("root")
    root.head, root.tail = (0, 0, 0), (0, 0, 0.25)
    for role in parts:
        b = arm.edit_bones.new(role)
        b.head, b.tail = pivots[role], pivots[role] + axes[role]*0.18
    for role, part in parts.items():
        name = part.get("parent", "root")
        require(name == "root" or name in {"steerFL", "steerFR"} and role == "wheel"+name[-2:],
                "部件父骨非法")
        arm.edit_bones[role].parent = arm.edit_bones[name]
    bpy.ops.object.mode_set(mode="OBJECT")
    for name, obj in objects.items():
        group = obj.vertex_groups.new(name=assigned.get(name, "root"))
        group.add(list(range(len(obj.data.vertices))), 1.0, "REPLACE")
        obj.parent = rig
        obj.modifiers.new("rigid_skin", "ARMATURE").object = rig
    bpy.context.view_layer.update()
    return {k: {"axis": vec(axes[k]), "pivot": vec(pivots[k]),
                "recenterDeg": p.get("recenterDeg", 0), "meshes": p["meshes"],
                "parent": p.get("parent", "root"), "axisCheck": axes_checked.get(k)}
            for k, p in parts.items()}


def motion_distance(a, b):
    require(len(a) == len(b) and a, "姿态测试改变了网格拓扑")
    return max((x-y).length for x, y in zip(a, b))


def check_skin(objects, rig):
    names = {b.name for b in rig.data.bones}
    errors = {}
    for name, obj in objects.items():
        mods = [m for m in obj.modifiers if m.type == "ARMATURE" and m.object == rig and m.show_viewport]
        require(len(mods) == 1, "网格未绑定唯一有效骨架：" + name)
        groups = {g.index for g in obj.vertex_groups if g.name in names}
        errors[name] = max(abs(1-sum(g.weight for g in v.groups if g.group in groups))
                           for v in obj.data.vertices)
        require(errors[name] < 1e-4, "未绑定顶点或权重未归一：" + name)
    return max(errors.values())


def check_pose(objects, spec, kind):
    rigs = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    require(len(rigs) == 1, "需要且仅允许一套骨架")
    rig = rigs[0]
    vehicle = kind == "vehicle"
    if vehicle:
        require({b.name for b in rig.data.bones} == VEHICLE_ROLES | {"root"}, "车辆骨架缺少部件")
        probes = [{"bone": name, "axis": "Y", "degrees": p["degrees"]}
                  for name, p in spec["parts"].items()]
    else:
        require(rig.name == spec["armature"] and len(rig.data.bones) == spec["requiredBoneCount"],
                "行人骨骼或骨架名称与配置不一致")
        require(set(objects) == set(spec["meshes"]), "行人网格清单不符")
        probes = spec["probes"]
        require(probes and len({p["bone"] for p in probes}) == len(probes), "行人姿态验证配置不完整")
    error = check_skin(objects, rig)
    rest = positions(objects.values())
    covered = set()
    results = {}
    for entry in probes:
        name = entry["bone"]
        bone = rig.pose.bones.get(name)
        require(bone is not None and 0 < abs(entry["degrees"]) <= 90, "试转关节或角度不合法：" + name)
        before = bone.matrix_basis.copy()
        axis = rotate_axis(entry["axis"])
        try:
            bone.matrix_basis = before @ Matrix.Rotation(math.radians(entry["degrees"]), 4, axis)
            moved = positions(objects.values())
        finally:
            bone.matrix_basis = before
        after = positions(objects.values())
        shifts = {n: motion_distance(rest[n], moved[n]) for n in rest}
        active = {n for n in shifts if shifts[n] > 1e-5}
        residual = max(motion_distance(rest[n], after[n]) for n in rest)
        require(active and residual < 1e-5, "试转未生效或恢复失败：" + name)
        if vehicle:
            expected = set(spec["parts"][name]["meshes"])
            for child in spec["parts"].values():
                if child.get("parent") == name:
                    expected.update(child["meshes"])
            require(active == expected, f"骨骼 {name} 运动范围与声明不符：{sorted(expected ^ active)}")
        covered.update(active)
        results[name] = {"degrees": entry["degrees"], "axis": entry["axis"],
                         "moved": sorted(active), "maxMotionM": max(shifts.values()),
                         "restoreErrorM": residual}
    if not vehicle:
        require(covered == set(objects), "有行人网格未随骨骼运动")
    return {"bones": len(rig.data.bones), "weightSumMaxError": error, "motions": results}
