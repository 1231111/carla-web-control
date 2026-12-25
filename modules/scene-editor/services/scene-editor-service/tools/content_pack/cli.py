"""Offline CARLA content build CLI. Never installs packs or controls a world."""
import argparse
import json
from pathlib import Path
import sys
import zipfile
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline import BuildError, capture_target_runtime, execute_build, plan_build, probe_toolchain


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    target = sub.add_parser('observe-target')
    target.add_argument('--runtime', type=Path, required=True)
    target.add_argument('--receipt', type=Path, required=True)
    probe = sub.add_parser('probe')
    probe.add_argument('--config', type=Path, required=True)
    probe.add_argument('--report', type=Path, required=True)
    plan = sub.add_parser('plan')
    plan.add_argument('--config', type=Path, required=True)
    plan.add_argument('--profile', type=Path, required=True)
    plan.add_argument('--package', type=Path, required=True)
    plan.add_argument('--delivery', type=Path, required=True)
    plan.add_argument('--workspace', type=Path, required=True)
    build = sub.add_parser('build')
    build.add_argument('--plan', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == 'observe-target':
            report = capture_target_runtime(args.runtime)
            args.receipt.parent.mkdir(parents=True,exist_ok=True)
            with args.receipt.open('x',encoding='utf-8') as stream:
                json.dump(report,stream,ensure_ascii=False,allow_nan=False,indent=2)
        elif args.command == 'probe':
            if args.report.exists():
                raise BuildError('report-already-exists')
            report = probe_toolchain(json.loads(args.config.read_text(encoding='utf-8')))
            args.report.parent.mkdir(parents=True, exist_ok=True)
            with args.report.open('x', encoding='utf-8') as stream:
                json.dump(report, stream, ensure_ascii=False, allow_nan=False, indent=2)
        elif args.command == 'plan':
            report = plan_build(args.package, args.delivery,
                json.loads(args.profile.read_text(encoding='utf-8')),
                json.loads(args.config.read_text(encoding='utf-8')), args.workspace)
        else:
            report = execute_build(args.plan)
        print(json.dumps(report, ensure_ascii=True, allow_nan=False))
        return 2 if report.get('status') == 'BLOCKED' or report.get('ready') is False else (1 if report.get('status') in ('FAILED', 'UNKNOWN', 'CANCELLED') else 0)
    except (BuildError, OSError, EOFError, ValueError, TypeError, KeyError, zipfile.BadZipFile, tarfile.TarError) as exc:
        print(json.dumps({'status': 'FAILED', 'message': str(exc)[:1000],
                          'engineVerified': False, 'productionAccepted': False}, ensure_ascii=True), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
