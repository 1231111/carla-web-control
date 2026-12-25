"""Public contract index for the simulation gateway.

The implementation of each wire contract remains in its owning domain module;
this package is the stable discovery surface used by the standalone release.
It intentionally re-exports no copied protocol definitions.
"""

CONTRACTS = {
    "braking": "application.runtime.braking_contract",
    "authoring-plan-v1": "application.runtime.authoring_run_contract_v1",
    "authoring-plan-v2": "application.runtime.authoring_run_contract_v2",
    "raw-sensors": "application.runtime.raw_archive_contracts",
}

__all__ = ["CONTRACTS"]
