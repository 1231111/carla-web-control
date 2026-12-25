"""Run inside pinned Blender. Reopen both artifacts independently before attesting."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import traceback

import bpy
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from frames import check_frame, frame_for
from fbx_materials import add_pbr, verify_pbr
from gltf_materials import preserve_iridescence
from geometry import (add_collider, artifact, bounds, collider_name, collision, glb_document,
                      export_fbx, export_glb, load, meshes, positions, require,
                      validate_visual, vec)
from materials import (attach_fbx_materials, attach_variants, choose_head,
                       clean_materials, verify_lights)
from rigging import add_rig, check_pose
from run import profile_for, publish, sha


def inspect(objects, profile):
    spec = profile["mapping"]
    require(spec["anchor"] in objects, "主体网格未找到")
    layout = validate_visual(objects)
    box = bounds(positions(objects.values()))
    layout.update(boundsM=list(map(vec, box)))
    if profile["kind"] == "traffic-light":
        layout["signals"] = verify_lights(objects, spec)
    else:
        layout["rig"] = check_pose(objects, spec, profile["kind"])
    return layout, box


def compare_box(box, actual):
    require(max((a-b).length for a, b in zip(box, actual)) < 0.0001, "复读包围盒与源几何不符")


def verify(path, profile, expected, box):
    load(path)
    group = meshes()
    if path.suffix == ".fbx":
        name = collider_name(profile["mapping"]["anchor"])
        collider = group.pop(name, None)
        require(collider and len(collider.data.vertices) == 8, "FBX 缺少有效的 UCX 盒碰撞体")
        compare_box(box, bounds(positions([collider])))
    actual, read_box = inspect(group, profile)
    compare_box(box, read_box)
    require(set(actual["meshes"]) == set(expected["meshes"]),
            f"{path.suffix} 可视网格清单不一致：{sorted(set(actual['meshes']) ^ set(expected['meshes']))}")
    for key, original in expected["meshes"].items():
        recovered = actual["meshes"][key]
        require(recovered["triangles"] == original["triangles"], "三角面数变化：" + key)
        require(recovered["materials"] == original["materials"], "材质分配变化：" + key)
        require(recovered["uvLayers"] == original["uvLayers"], "UV 层数变化：" + key)
    for joint, probe in expected.get("rig", {}).get("motions", {}).items():
        moved = actual["rig"]["motions"][joint]
        require(moved["moved"] == probe["moved"]
                and abs(moved["maxMotionM"] - probe["maxMotionM"]) < 1e-4,
                "复读关节运动与原件不一致：" + joint)
    if "signals" in expected:
        require(actual["signals"] == expected["signals"], "复读灯面状态或纹理与原件不一致")
        for slot in expected["signals"].values():
            mesh = group[slot["lens"]].data
            if path.suffix == ".fbx":
                require(mesh.materials.find(slot["on"]) >= 1, "FBX 灯面缺少独立亮灯槽")
            else:
                require(any(v.material and v.material.name == slot["on"] and v.material_slot_index == 0
                            for v in mesh.gltf2_variant_mesh_data), "GLB 灯面缺少独立亮灯变体")
    actual["frameCheck"] = check_frame(path, profile, group)
    return actual


def save_workbench_source(path, profile, visual, collider):
    """A distinct editable source for the existing modeling delivery workflow.

    Preserve vertices/materials/weights; apply the reviewed basis and explicit
    wheel mapping. No donor geometry, guessed part names or scale fitting.
    """
    require(profile['kind'] == 'vehicle', '此源转换器只支持已审核四轮车辆配置')
    spec = profile['mapping']
    wheels = {label:{'bone':'wheel'+label,'mesh':spec['parts']['wheel'+label]['axisPlaneMesh']}
              for label in ('FL','FR','RL','RR')}
    basis = profile['coordinateFrame']['blender']
    forward, left, up = (Vector(basis[k]) for k in ('forward','left','up'))
    rotation = Matrix((forward,left,up)).to_4x4()
    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    for obj in roots:
        obj.matrix_world = rotation @ obj.matrix_world
    bpy.context.view_layer.update()
    min_z = min((obj.matrix_world @ Vector(corner)).z for obj in visual.values() for corner in obj.bound_box)
    ground = Matrix.Translation((0,0,-min_z))
    for obj in roots:
        obj.matrix_world = ground @ obj.matrix_world
    collider.name = 'collision_body'
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'; scene.unit_settings.scale_length = 1
    scene['awhil_units'] = 'meter'; scene['awhil_forward_axis'] = '+X'; scene['awhil_up_axis'] = '+Z'
    scene['awhil_semantic_map'] = json.dumps({'schemaVersion':'aw-hil.model-semantics/1','type':'vehicle','wheels':wheels})
    scene['awhil_preparation'] = json.dumps({'sourceSha256':profile['sourceSha256'],'license':profile['license'],
        'basisConversion':{'from':basis,'to':{'forward':'+X','left':'+Y','up':'+Z'}},'groundOffsetM':-min_z,
        'geometryDecimated':False,'texturesResized':False,'engineVerified':False,'productionAccepted':False})
    bpy.ops.wm.save_as_mainfile(filepath=str(path),compress=True)
    return {**artifact(path),'semanticMap':json.loads(scene['awhil_semantic_map'])}


def process(args):
    lock = json.loads((HERE / "blender-lock.json").read_bytes())
    require(bpy.app.version_string == lock["version"] and bpy.app.build_hash.decode() == lock["build"],
            "Blender 构建版本不符")
    source, output = args.source, args.output
    fbx = output.with_suffix(".fbx")
    manifest = output.with_suffix(".manifest.json")
    profile = profile_for(args.profile, source, args.kind)
    spec = profile["mapping"]
    frame = frame_for(profile)
    load(source)
    if args.kind == "traffic-light":
        choose_head(meshes(), spec)
    visual = meshes()
    changes = clean_materials(visual, spec)
    mapping = add_rig(visual, spec) if args.kind == "vehicle" else spec
    original, box = inspect(visual, profile)
    hitbox = collision(box)
    if args.kind == "traffic-light":
        attach_variants(visual, spec)
    export_glb(output, json.dumps(profile["license"], ensure_ascii=False))
    changes.extend(preserve_iridescence(source, output, spec))
    attach_fbx_materials(visual)
    collider = add_collider(box, spec["anchor"])
    collider_info = {"name": collider.name, "points": sorted(map(vec, positions([collider])[collider.name]))}
    collider_sha = hashlib.sha256(json.dumps(collider_info, sort_keys=True).encode()).hexdigest()
    export_fbx(fbx)
    bindings = add_pbr(fbx, output)
    workbench = save_workbench_source(args.workbench_source,profile,visual,collider) if args.workbench_source else None
    reread = {path.suffix[1:]: verify(path, profile, original, box) for path in (output, fbx)}
    pbr = verify_pbr(fbx, bindings)
    required = set(original["textureSha256"])
    for lamp in original.get("signals", {}).values():
        required.add(lamp["emissiveSha256"])
    retained = {binding["sha256"] for binding in bindings}
    require(required <= retained, "导出后丢失原始贴图")
    require(original["textureSha256"] == reread["glb"]["textureSha256"], "GLB 活动材质贴图改变")
    pbr["imageSha256"] = sorted(retained)
    pbr["nativeFBXImageCount"] = len(reread["fbx"]["textureSha256"])
    require(not retained & set(spec.get("neutralImageSha256", [])), "产物包含受限图像")
    if "garmentSha256" in spec:
        original_garment = profile["preparation"]["fabric"]["originalSha256"]
        require(spec["garmentSha256"] in retained and original_garment not in retained, "衣物图集未经中和")
    gltf = glb_document(output)
    metadata = {k: gltf.get(k, []) for k in ("materials", "textures", "samplers")}
    pbr["materialCount"] = len(metadata["materials"])
    pbr["requiresShaderMapping"] = any(slot.startswith("glTF_") for slot in pbr["supplementalSlots"])
    evidence = dict(coordinateFrame=frame, frameChecks={k: v["frameCheck"] for k, v in reread.items()},
                    pbr=pbr, status="passed", kind=args.kind, blender=bpy.app.version_string,
                    sourceSha256=sha(source), profileSha256=sha(args.profile),
                    sourceFormat=source.suffix.lower()[1:], license=profile["license"],
                    dimensions=hitbox["dimensions"], collision=hitbox, colliderSha256=collider_sha,
                    collider=collider_info, mapping=mapping, meshCount=original["meshCount"],
                    materials=original["materials"], outputSha256=sha(output), fbxSha256=sha(fbx),
                    artifacts={"preview": artifact(output), "fbx": artifact(fbx)},
                    engineVerified=False, productionAccepted=False)
    if workbench:
        evidence['workbenchSource'] = workbench
    publish(manifest, {**evidence, "materialBindings": bindings, "glTFMaterials": metadata,
                       "schemaVersion": "aw-hil.blender-manifest/1"})
    evidence["artifacts"]["manifest"] = artifact(manifest)
    publish(args.report, {**evidence, "beforeExport": original, "readback": reread,
                          "changes": changes, "schemaVersion": "aw-hil.blender-report/1"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", required=True)
    for name in ("source", "profile", "output", "report"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument('--workbench-source', type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    try:
        process(args)
    except Exception as exc:
        traceback.print_exc()
        publish(args.report, {"status": "failed", "message": str(exc)[:512] or "Blender 检查失败"})
        raise
