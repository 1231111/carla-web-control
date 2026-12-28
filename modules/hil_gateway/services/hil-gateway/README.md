# Independent HIL gateway service

Python 3.12. Install `requirements.txt`, set the example TLS/token/data environment
variables with real deployment values, and run `python main.py`. Import starts no
listener or device. All routes require existing cluster-version and mTLS service
authentication. Platform public `/api/v1/hil/...` requests must pass the Redis token
proxy before using these internal routes.

`/internal/v1/hil`: GET/POST `devices`, GET `devices/{id}`, POST
`devices/{id}/check`, POST `devices/{id}/bind` (`runId`), GET/POST `signal-maps`,
POST `sessions/{id}/frame`, `sessions/{id}/release`, `sessions/{id}/emergency-stop`
(`reason`), GET `monitoring`. Check observes exact identity/versions, power,
heartbeat, signal readback, emergency-stop self-test and interlock. A check does
not itself power hardware or toggle an emergency stop. Those actions belong to
the approved device protocol and documented operator procedure.

Ethernet wire: network-order 4-byte length, then UTF-8 strict JSON, maximum256KiB.
Request `{contractVersion:"aw-hil.hil-wire/1",operation,authorization,payload}`.
Operations `check`, `frame`, `emergency-stop`. Check/status reply includes exact
model/serial/firmware/software/mapping versions, powered, heartbeatSequence,
voltage, temperatureC, faultCodes, emergencyStop, interlock, signalReadback,
emergencyStopTestPassed, fixtureOnly. Frame reply is `{header,status,signals}`;
header echoes run/vehicle/frame/simTime; control signal scalars use the immutable
mapping. Emergency stop confirms `{emergencyStop:true,applied:true}`. A failed or
missing reply never counts as applied. The device controller must implement this
versioned wire or use a separately qualified adapter.

Signals map input IDs to declared fields/units/scales/ranges and device output
signals to throttle/brake/steer. Ground truth is forbidden. Exact frame identity,
finite/range checks and deadline precede control return. Output is a software
control receipt for the sole simulation writer. Heartbeat loss, over-temperature,
voltage faults, active device codes, stale output, timeout or emergency stop cause
safe-stop evidence and resource release. A20ms watchdog observes leased sessions.

`data/devices.json` persists registration/maps; restart resets readiness and
requires another physical check. Credential file paths and addresses are redacted
from API objects. No actual controller is connected in this implementation task;
fixture protocol tests and software checks do not constitute HIL acceptance.

CAN now has an explicit executable bit-layout transport, described in
[contracts/can.md](contracts/can.md). Register the immutable signal map first,
then provide its exact `aw-hil.hil-can-map/1` as `transport.encoding`; every
frame includes complete Run/vehicle/native clock, mapping identity and hardware
monitoring/interlock/emergency fields. Optional `python-can` is loaded only for
a configured CAN device. Missing mapping/library/interface stays blocked;
virtual buses remain fixture-only. No DBC, arbitration IDs, safety bits or
device identity are inferred. Injected-bus tests exercise encoding/readback and
the existing safety lifecycle, and do not qualify physical HIL.
