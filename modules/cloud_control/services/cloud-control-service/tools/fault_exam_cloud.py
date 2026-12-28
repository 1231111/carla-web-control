"""Explicit negative-test wrapper; never a performance or acceptance candidate.

Fault flags are process argv, frozen with a distinct registration/version. The
reference candidate and shared policy are unchanged by this wrapper.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from cluster_runtime.exam_contracts import output_header
from aw_cloud_control.reference_candidate import infer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shared-reservation", action="store_true")
    parser.add_argument("--fault", choices=("reject", "timeout", "crash"))
    parser.add_argument("--after", type=int, default=0,
                        help="allow this many formal frames per Run before explicit fault injection")
    options = parser.parse_args()
    if not 0 <= options.after <= 12000: parser.error("--after must be 0..12000")
    shared_state = {} if options.shared_reservation else None
    counts = {}
    for line in sys.stdin:
        frame = json.loads(line)
        health = frame.get("runId") == "health-fixture" and bool(frame.get("inputs")) and all(
            row.get("fixture") is True for row in frame["inputs"].values())
        if not health:
            run = frame.get("runId")
            count = counts.get(run, 0)
            counts[run] = count + 1
            if options.fault and count >= options.after:
                if options.fault == "crash": return 17
                if options.fault == "timeout":
                    time.sleep(float(frame["deadlineMs"]) / 1000 + .25)
                else:
                    output = output_header(frame, "cloud_control", "rejected", "explicit-negative-test: reject")
                    print(json.dumps(output, allow_nan=False, separators=(",", ":")), flush=True)
                    continue
        try:
            output = infer(frame, shared_state)
        except Exception as exc:
            output = output_header(frame, "cloud_control", "rejected", type(exc).__name__ + ": " + str(exc))
        print(json.dumps(output, allow_nan=False, separators=(",", ":")), flush=True)
    return 0


if __name__ == "__main__": raise SystemExit(main())
