"""Real private process slot keeps arbitrary editor vehicle IDs in both headers."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_exam_registry import ExamRegistry,registration,selections,WORKER
from cluster_runtime.input_catalog import fixed_check_frame

EGO="actor-e63415dd-2e35-4047-8819-84c5160c3373"


def test_process_slot_does_not_rewrite_editor_actor_uuid_to_ego(tmp_path):
    worker=tmp_path/"private-id-worker.py";worker.write_text(WORKER,encoding="utf8")
    registry=ExamRegistry(tmp_path/"registry",slots=1)
    try:
        config=registration("control",[sys.executable,"-B","-u",str(worker)])
        identity=registry.register(config)["id"]
        assert registry.check(identity)["state"]=="ready"
        lease=registry.lease({"runId":"private-editor-id-run","algorithmId":identity})
        frame=fixed_check_frame("control",selections("control"))
        frame.update(runId="private-editor-id-run",vehicleId=EGO,frameId=91,simTimeSec=4.55)
        for observation in frame["inputs"].values():observation.update(frameId=91,simTimeSec=4.55)
        result=registry.execute(lease["leaseId"],frame)
        assert result["status"]=="ok",result
        assert result["output"]["vehicleId"]==EGO and result["output"]["runId"]==frame["runId"]
        assert EGO in registry.leases[lease["leaseId"]]["lastFrames"]
        assert "ego" not in registry.leases[lease["leaseId"]]["lastFrames"]
    finally:registry.close()
