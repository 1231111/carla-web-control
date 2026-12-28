"""Explicit candidate failure injection; fixture checks remain separately tagged.

Faults apply only to real Run requests after the selected number of valid
requests. They are negative-path evidence, never substitute algorithm results.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--candidate",required=True,type=Path)
    parser.add_argument("--sensor-source-config")
    parser.add_argument("--fault",required=True,choices=("reject","timeout","crash","invalid-output"))
    parser.add_argument("--after",type=int,default=3)
    options=parser.parse_args()
    if not 0 <= options.after <= 12000: raise ValueError("bounded fault frame offset required")
    spec=importlib.util.spec_from_file_location("_exam_fault_base",options.candidate.resolve(strict=True))
    candidate_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(candidate_module)
    candidate=candidate_module.ReferenceCandidate(options.sensor_source_config)
    count=0
    for line in sys.stdin:
        frame=json.loads(line)
        if frame["runId"]!="health-fixture":
            count+=1
            if count>options.after:
                from cluster_runtime.exam_contracts import output_header
                if options.fault=="crash": os._exit(23)
                if options.fault=="timeout": threading.Event().wait()
                if options.fault=="reject":
                    output=output_header(frame,frame["contractVersion"].split("/")[0],"rejected","explicit-negative-path-injection")
                else:
                    output=candidate.infer(frame);output["frameId"]+=1
                print(json.dumps(output,allow_nan=False,separators=(",",":")),flush=True)
                continue
        try:
            output=candidate.infer(frame)
        except Exception as exc:
            from cluster_runtime.exam_contracts import output_header
            output=output_header(frame,frame["contractVersion"].split("/")[0],"rejected",type(exc).__name__+": "+str(exc))
        print(json.dumps(output,allow_nan=False,separators=(",",":")),flush=True)


if __name__=="__main__":main()
