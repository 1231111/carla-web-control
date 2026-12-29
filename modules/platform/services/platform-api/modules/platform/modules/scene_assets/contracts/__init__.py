"""Versioned read contracts; catalogue readiness never authorizes execution."""
CATALOG_VERSION = "aw-hil.scene-assets-catalog/1"
REFERENCE_VERSION = "aw-hil.scene-assets-reference/1"
SOURCES = ("scenario", "official-scene", "resource", "actor-asset")
READ_ROLES = {"viewer", "operator", "admin"}


def read_only_status():
    return {"engineVerified": False, "productionAccepted": False,
            "readiness": {"ready": False, "reason": "catalog-only-not-execution-preflight"}}
