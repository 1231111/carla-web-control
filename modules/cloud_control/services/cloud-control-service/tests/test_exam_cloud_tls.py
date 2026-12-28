"""Real independent mTLS cloud process and runtime client; no CARLA writes."""
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory

ROOT = next(p for p in Path(__file__).resolve().parents if (p/"deploy/cluster/test_tls_helpers.py").is_file())
sys.path.insert(0, str(ROOT/"deploy/cluster"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT/"modules/simulation/services/simulation-service"))
from test_tls_helpers import TestTLS
from test_exam_cloud_control import binding, frame, acks
from application.runtime.exam_clients import ExamCloudClient
from cluster_runtime.transport import ServiceUnavailable
from aw_cloud_control.policy import SHARED_RESERVATION_POLICY
import pytest


def test_runtime_client_real_mutual_tls_two_ack_stages_and_abort():
    with TemporaryDirectory() as temporary:
        tls = TestTLS(Path(temporary))
        token = tls.token_file("cloud-admin")
        settings = {"AW_CLOUD_MODE": "production", "AW_CLOUD_DATA_DIR": str(Path(temporary)/"cloud-data"),
            "AW_CLOUD_ADMIN_KEY": Path(token).read_text(encoding="ascii"),
            **{"AW_CLOUD_"+slot+"_KEY": secrets.token_urlsafe(32) for slot in ("V1", "V2", "V3", "V4")}}
        script = ROOT/"modules/cloud_control/services/cloud-control-service/main.py"
        with tls.service(script, "cloud-control", settings, token) as url:
            endpoint = tls.endpoint(url, token)
            try:
                client = ExamCloudClient(endpoint)
                assert client.bind("exam-run", binding())["state"] == "ready"
                reply = client.frame("exam-run", frame())
                assert client.query("exam-run")["state"] == "awaiting-constraint-ack"
                assert client.acks("exam-run", acks(reply))["state"] == "awaiting-native-ack"
                assert client.acks("exam-run", acks(reply, "native-readback"))["state"] == "ready"
                assert client.close("exam-run")["state"] == "closed"
                run = "failed-run"
                client.bind(run, binding(run=run))
                client.frame(run, frame(run=run))
                with pytest.raises(FileExistsError): client.close(run)
                aborted = client.abort(run, "explicit test failure; no native execution claimed")
                assert aborted["state"] == "aborted" and aborted["safetyStopRequired"]
                assert aborted["acks"] == {} and not aborted["productionAccepted"]
            finally:
                endpoint.close()


def test_shared_policy_real_mtls_negative_ack_and_late_ack_are_audited_and_stop_all():
    with TemporaryDirectory() as temporary:
        tls = TestTLS(Path(temporary)); token = tls.token_file('cloud-admin')
        settings = {'AW_CLOUD_MODE':'production','AW_CLOUD_DATA_DIR':str(Path(temporary)/'cloud-data'),
            'AW_CLOUD_ADMIN_KEY':Path(token).read_text(encoding='ascii'),'AW_CLOUD_ACK_TIMEOUT_MS':'100',
            **{'AW_CLOUD_'+slot+'_KEY':secrets.token_urlsafe(32) for slot in ('V1','V2','V3','V4')}}
        script=ROOT/'modules/cloud_control/services/cloud-control-service/main.py'
        with tls.service(script,'cloud-control',settings,token) as url:
            endpoint=tls.endpoint(url,token);client=ExamCloudClient(endpoint)
            try:
                cfg=binding(run='shared-mtls');cfg.update(implementationVersion='shared-candidate-1',policyVersion=SHARED_RESERVATION_POLICY)
                client.bind('shared-mtls',cfg)
                def request(index):
                    value=frame(index,run='shared-mtls')
                    for i,row in enumerate(value['inputs']['cloud_bsm']['data']['vehicles']):
                        row['position']={'x':float(-20-i*10),'y':-20.,'z':0.}
                    return value
                reply=client.frame('shared-mtls',request(0))
                assert [c['action']for c in reply['commands']]==['proceed','yield','yield','yield']
                negative=acks(reply,reject=cfg['vehicleIds'][2])
                result=client.acks('shared-mtls',negative)
                assert result['state']=='degraded' and result['safetyStopRequired']
                stopped=client.frame('shared-mtls',request(1))
                assert all(c['action']=='stop' and c['targetSpeedMps']==0 for c in stopped['commands'])
                # This is an actual service deadline: no client-side timestamp
                # or fixture ACK is used to backdate acceptance.
                import time
                time.sleep(.15)
                assert client.query('shared-mtls')['state']=='degraded'
                with pytest.raises(FileExistsError):client.acks('shared-mtls',acks(stopped))
                aborted=client.abort('shared-mtls','late ACK leaves no native execution claim')
                assert aborted['state']=='aborted' and aborted['safetyStopRequired']
                assert not aborted['productionAccepted']
            finally:endpoint.close()
