"""Validate reviewed actor-local coordinates and measure them on each reimport."""
from __future__ import annotations

import math
import re

import bpy
from io_scene_fbx import parse_fbx
from mathutils import Matrix, Vector

from geometry import require, vec


# Exporter's Y-up basis change. Neither geometry nor the pivot is recentered here.
TO_GLB = Matrix(((1, 0, 0), (0, 0, 1), (0, -1, 0)))
FBX_AXES = {"axisForward": "-Y", "axisUp": "Z", "globalSettings": {
    "UpAxis": 2, "UpAxisSign": 1, "FrontAxis": 1, "FrontAxisSign": 1,
    "CoordAxis": 0, "CoordAxisSign": -1, "UnitScaleFactor": 100.0,
}}


def finite_vector(values):
    require(type(values) is list and len(values) == 3
            and all(type(x) in (float, int) and math.isfinite(x) for x in values),
            "坐标必须是有限三元向量")
    return Vector(values)


def frame_for(profile):
    frame = profile.get("coordinateFrame")
    require(isinstance(frame, dict) and frame.get("schemaVersion") == "aw-hil.asset-frame/1",
            "缺少经审核的资产坐标声明，不能推测模型朝向")
    require(frame.get("reviewedSourceSha256") == profile["sourceSha256"]
            and re.fullmatch("[0-9a-f]{64}", str(frame.get("directionEvidenceSha256", ""))),
            "坐标审核证据或绑定原件无效")
    require(frame.get("unit") == "m" and frame.get("handedness") == "right"
            and frame.get("originPolicy") == "asset-origin" and frame.get("collisionSpace") == "blender",
            "坐标单位、手性、锚点或碰撞体参考系不合法")
    for space in ("blender", "glb"):
        basis = frame.get(space)
        require(type(basis) is dict and set(basis) == {"forward", "left", "up", "origin"},
                "轴向声明不完整：" + space)
        front, left, up, origin = [finite_vector(basis[k]) for k in ("forward", "left", "up", "origin")]
        require(all(abs(axis.length-1) < 1e-6 for axis in (front, left, up)) and
                abs(front.dot(up)) < 1e-6 and (up.cross(front)-left).length < 1e-6,
                "资产坐标轴不是右手正交单位基")
        require(origin.length == 0, "资产原点必须保持原有位置")
    require(frame["blender"]["up"] == [0, 0, 1], "制作坐标要求 Z 向上")
    for key, axis in frame["blender"].items():
        require((TO_GLB @ Vector(axis)-Vector(frame["glb"][key])).length < 1e-6,
                "GLB 与制作坐标不匹配：" + key)
    require(frame.get("fbxExport") == FBX_AXES, "FBX 导出轴或单位声明不匹配")
    return frame


def check_direction(vector, frame):
    up = Vector(frame["blender"]["up"])
    level = (vector - up*vector.dot(up)).normalized()
    require(level.dot(Vector(frame["blender"]["forward"])) >= 0.999999,
            "实际水平前向与审核轴向不符")
    return {"measuredBlender": vec(level), "measuredGLB": vec(TO_GLB @ level)}


def center(obj):
    return sum((obj.matrix_world @ v.co for v in obj.data.vertices), Vector()) / len(obj.data.vertices)


def check_joints(frame, proof, objects):
    rig, = (o for o in bpy.context.scene.objects if o.type == "ARMATURE")

    def midpoint(names):
        require(isinstance(names, list) and names and len(names) == len(set(names)) and
                all(n in rig.data.bones for n in names), "前向关节证据缺失")
        return sum((rig.matrix_world @ rig.data.bones[n].head_local for n in names), Vector())/len(names)

    start, end = midpoint(proof["fromJoints"]), midpoint(proof["toJoints"])
    result = check_direction(end-start, frame)
    reference = objects.get(proof["frontMesh"])
    require(reference and (center(reference)-end).dot(end-start) > 0, "前部网格方向与关节不符")
    return {**result, "fromBlender": vec(start), "toBlender": vec(end),
            "frontMeshCenterBlender": vec(center(reference))}


def check_lenses(frame, proof, objects):
    sign = proof["normalSign"]
    require(type(sign) is int and sign in (1, -1), "缺少透镜朝向相对法线的符号")
    # UCX is not visible geometry and must not occlude either ray during reimport.
    extra = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.name not in objects]
    hidden = [o.hide_get() for o in extra]
    result = {}
    try:
        for obj in extra:
            obj.hide_set(True)
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        for name in proof["lenses"]:
            obj = objects[name]
            normal_matrix = obj.matrix_world.to_3x3().inverted().transposed()
            axis = sum((normal_matrix @ f.normal * f.area for f in obj.data.polygons), Vector()).normalized()
            direction = check_direction(axis*sign, frame)
            point = center(obj)
            forward = Vector(frame["blender"]["forward"])
            distance = 1 + max((o.matrix_world @ Vector(c)-point).length
                               for o in objects.values() for c in o.bound_box)
            hits = []
            for v in (forward, -forward):
                ray = bpy.context.scene.ray_cast(graph, point + v*distance, -v)
                require(ray[0], "灯面前后遮挡验证未命中")
                hits.append(ray[4].name)
            require(hits == [name, proof["backMesh"]], "灯面开口侧与审核方向不符")
            result[name] = {**direction, "areaNormalBlender": vec(axis),
                            "frontFirstHit": hits[0], "backFirstHit": hits[1]}
    finally:
        for obj, state in zip(extra, hidden):
            obj.hide_set(state)
        bpy.context.view_layer.update()
    return result


def check_frame(path, profile, objects):
    frame = profile["coordinateFrame"]
    proof = frame["directionProof"]
    if profile["kind"] == "traffic-light":
        expected = {slot["lens"] for slot in profile["mapping"]["slots"].values()}
        require(proof["type"] == "lens-normal-and-occlusion"
                and len(proof["lenses"]) == len(expected) and set(proof["lenses"]) == expected,
                "灯体方向证据未涵盖所有透镜")
        result = {"lenses": check_lenses(frame, proof, objects)}
    else:
        require(proof["type"] == "joint-centers-and-forward-mesh", "缺少关节前向证据")
        result = check_joints(frame, proof, objects)
    if path.suffix == ".fbx":
        tree, _ = parse_fbx.parse(str(path))
        settings = next(item for item in tree.elems if item.id == b"GlobalSettings")
        props = next(item for item in settings.elems if item.id == b"Properties70")
        expected = frame["fbxExport"]["globalSettings"]
        values = {p.props[0].decode(): p.props[-1] for p in props.elems if p.props[0].decode() in expected}
        require(values == expected, "FBX 文件实际轴向或单位与导出声明不符")
        result["globalSettings"] = values
    return result
