"""Source-qualified directory and exact references, retaining original owners."""
from copy import deepcopy

from ..contracts import CATALOG_VERSION, REFERENCE_VERSION, SOURCES, read_only_status


class SceneAssetCatalog:
    def __init__(self, providers):
        if not providers or set(providers) - set(SOURCES):
            raise ValueError("only declared read-only scene/asset sources are supported")
        self._providers = dict(providers)

    def _sources(self, source):
        if source is None:
            return sorted(self._providers)
        if source not in SOURCES:
            raise ValueError("unknown scene/asset source")
        if source not in self._providers:
            raise FileNotFoundError("scene/asset source is unavailable")
        return [source]

    async def list(self, actor, *, source=None, kind=None, identity=None, offset=0, limit=100):
        if identity is not None and source is None:
            raise ValueError("an exact catalogue id requires its source")
        rows = []
        for name in self._sources(source):
            supplied = await self._providers[name].list(deepcopy(actor))
            if len(supplied) > 10000:
                raise ValueError("source catalogue exceeds bounded directory limit")
            for row in supplied:
                if (kind is None or row["kind"] == kind) and (identity is None or row["id"] == identity):
                    rows.append({**deepcopy(row), "source": name, **read_only_status()})
        rows.sort(key=lambda row: (row["source"], row["name"], row["id"]))
        return {"contractVersion": CATALOG_VERSION, "items": rows[offset:offset+limit],
                "offset": offset, "limit": limit, "total": len(rows),
                "hasMore": offset+limit < len(rows), "productionAccepted": False}

    async def resolve(self, actor, source, identity, version):
        self._sources(source)
        record = await self._providers[source].get(deepcopy(actor), identity, version)
        resolved_version = int(version) if source in {"resource", "actor-asset"} else version
        return {"contractVersion": REFERENCE_VERSION, "source": source, "id": identity,
                "version": resolved_version, "record": deepcopy(record), **read_only_status()}
