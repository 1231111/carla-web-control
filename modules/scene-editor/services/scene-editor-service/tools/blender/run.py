"""Trusted CLI. The HTTP boundary owns the job directory and request limits."""
from __future__ import annotations

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def sha(path):
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("JSON 包含重复字段")
    return row


def profile_for(path, source, kind):
    if path.stat().st_size > 256 * 1024:
        raise ValueError("部件配置过大")
    profile = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if not isinstance(profile, dict) or profile.get("schemaVersion") != "aw-hil.blender-profile/1":
        raise ValueError("不支持的资产制作配置")
    if profile.get("kind") != kind or not isinstance(profile.get("mapping"), dict):
        raise ValueError("资产类型与部件配置不匹配")
    license = profile.get("license")
    if not isinstance(license, dict) or any(
        not isinstance(license.get(k), str) or not license[k].strip()
        for k in ("author", "origin", "name", "reference", "changes")
    ):
        raise ValueError("资产缺少来源、作者、许可或变更说明")
    if not all(license[k].startswith("https://") for k in ("reference", "origin")):
        raise ValueError("资产来源和许可须使用 HTTPS 链接")
    if source.suffix.lower() not in (".glb", ".fbx") or not 20 <= source.stat().st_size <= 128 * 1024**2:
        raise ValueError("仅支持不超过 128 MiB 的 GLB 或二进制 FBX")
    if not isinstance(profile["mapping"].get("anchor"), str) or not profile["mapping"]["anchor"]:
        raise ValueError("需要显式声明主体网格")
    if sha(source) != profile.get("sourceSha256"):
        raise ValueError("资产原件 SHA-256 与审核配置不符")
    return profile


def publish(path, value):
    with path.open("x", encoding="utf8") as out:
        json.dump(value, out, ensure_ascii=False, allow_nan=False, indent=2)
        out.write("\n")


def launch(args):
    source, output, report, profile = (p.resolve() for p in (args.source, args.output, args.report, args.profile))
    if output.parent != report.parent or report.suffix != ".json" or output.suffix != ".glb":
        raise ValueError("输出 GLB 和 JSON 报告必须在同一作业目录")
    artifacts = [output, output.with_suffix(".fbx"), output.with_suffix(".manifest.json")]
    workbench = getattr(args, 'workbench_source', None)
    if workbench:
        workbench = workbench.resolve()
        if workbench.suffix != '.blend' or workbench.parent != output.parent:
            raise ValueError('可编辑源须为同作业目录中的独立 .blend')
        artifacts.append(workbench)
    if report in artifacts or any(p.exists() for p in artifacts + [report]):
        raise ValueError("拒绝覆盖既有文件")
    lock = json.loads((HERE / "blender-lock.json").read_bytes())
    blender = args.blender or Path(os.environ.get("SCENE_EDITOR_BLENDER", ""))
    if not blender.is_file():
        raise FileNotFoundError("Blender 工具未接入")
    if sha(blender) != lock["executableSha256"]:
        raise ValueError("Blender 可执行文件与锁定版本摘要不一致")
    profile_for(profile, source, args.kind)
    command = [str(blender.resolve()), "--background", "--factory-startup", "--disable-autoexec",
               "--python-exit-code", "1", "--python", str(HERE / "export_pipeline.py"), "--"]
    with TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)
        staged = [stage / p.name for p in artifacts]
        result = stage / report.name
        completed = subprocess.run(command + [
            "--kind", args.kind, "--source", str(source), "--profile", str(profile),
            "--output", str(staged[0]), "--report", str(result)] +
            (['--workbench-source',str(staged[-1])] if workbench else []),
            cwd=tmp, timeout=300, check=False)
        if completed.returncode or not result.is_file():
            if result.is_file():
                raise ValueError(json.loads(result.read_bytes())["message"])
            raise RuntimeError("Blender 进程未生成有效报告")
        receipt = json.loads(result.read_bytes())
        if receipt.get("status") != "passed" or receipt.get("sourceSha256") != sha(source):
            raise ValueError("Blender 作业回执无效")
        for role, path in zip(("preview", "fbx", "manifest"), staged):
            expected = receipt["artifacts"][role]
            if (expected["fileName"] != path.name or expected["sha256"] != sha(path)
                    or expected["bytes"] != path.stat().st_size):
                raise ValueError("产物摘要与回执不符")
        if workbench:
            expected = receipt['workbenchSource']
            if expected['sha256'] != sha(staged[-1]) or expected['bytes'] != staged[-1].stat().st_size:
                raise ValueError('可编辑源摘要与回执不符')
        receipt["executableSha256"] = lock["executableSha256"]
        committed = []
        try:
            for src, dst in zip(staged, artifacts):
                os.link(src, dst)
                committed.append(dst)
            publish(result.with_suffix(".verified"), receipt)
            os.link(result.with_suffix(".verified"), report)
        except BaseException:
            for path in committed:
                path.unlink(missing_ok=True)
            raise


def main():
    sys.stderr.reconfigure(encoding="utf8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--blender", type=Path)
    parser.add_argument("--kind", required=True, choices=("vehicle", "pedestrian", "traffic-light"))
    parser.add_argument('--workbench-source', type=Path)
    for name in ("source", "profile", "output", "report"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        launch(args)
        return 0
    except Exception as exc:
        classification = "internal"
        message = "Blender 处理失败，请查看作业日志"
        if isinstance(exc, subprocess.TimeoutExpired):
            classification, message = "timeout", "Blender 处理超时，产物未确认"
        elif isinstance(exc, FileNotFoundError):
            classification, message = "unavailable", "未找到 Blender、资产原件或审核配置"
        elif isinstance(exc, ValueError):
            classification, message = "invalid", str(exc)[:512]
        error = dict(status="failed", classification=classification, message=message,
                     engineVerified=False, productionAccepted=False)
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        if not args.report.exists():
            publish(args.report, error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
