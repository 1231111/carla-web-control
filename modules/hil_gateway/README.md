# HIL gateway

Independent device service in `services/hil-gateway`. It owns model/firmware/software
registration, immutable signal maps, fixed hardware checks, same-frame signal exchange,
heartbeat monitoring, power/fault checks, interlock and emergency stop. It never writes
CARLA directly: the simulation process validates and applies returned control.

Real Ethernet devices use a length-prefixed, bounded JSON protocol over mutual TLS,
with explicit service credentials. CAN without an approved DBC/encoding and real
interface is blocked. The fixture transport is always `fixtureOnly=true`, blocked
for formal task binding, and cannot claim real HIL acceptance. No default device,
credential or anonymous API is provided. `productionAccepted=false`.

Read the service README for protocol and deployment details.
