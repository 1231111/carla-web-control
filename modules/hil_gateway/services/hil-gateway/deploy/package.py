"""Package this independent HIL service with its declared public contracts."""
import argparse
from pathlib import Path
import runpy

ROOT=Path(__file__).resolve().parents[5]
if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--output",required=True)
    args=parser.parse_args()
    builder=runpy.run_path(str(ROOT/"deploy/cluster/package_service.py"))
    print(builder["build_package"]("hil-gateway",Path(args.output)))
