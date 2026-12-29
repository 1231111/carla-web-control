"""Detached, read-only scene ports for cross-centre catalogues."""
from copy import deepcopy

from starlette.concurrency import run_in_threadpool


class ScenarioReadPort:
    def __init__(self, list_records, list_versions, read_version):
        self.list_records = list_records
        self.list_versions = list_versions
        self.read_version = read_version

    async def list(self, actor):
        rows, offset = [], 0
        while True:
            value = await self.list_records(projectId=None, status=None, summary=True,
                                            offset=offset, limit=200)
            page = value["data"]
            entries = page["scenarios"]
            for row in entries:
                versions = await self.list_versions(row["id"], summary=True)
                ids = [version["id"] for version in versions["data"]["versions"]]
                rows.append({"id": row["id"], "name": row.get("name", row["id"]),
                             "kind": "scene", "status": row.get("status", "unknown"),
                             "version": row.get("currentVersionId"), "versions": ids,
                             "updatedAt": row.get("updatedAt")})
            offset += len(entries)
            if offset >= page["total"]:
                return deepcopy(rows)
            if not entries or offset > 10000:
                raise ValueError("scenario catalogue exceeds bounded read or changed during paging")

    async def get(self, actor, identity, version):
        value = (await self.read_version(identity, version))["data"]
        if value.get("id") != version or value.get("scenarioId") != identity:
            raise ValueError("scenario version identity differs")
        return deepcopy(value)


class OfficialSceneReadPort:
    def __init__(self, list_records, read_version):
        self._list = list_records
        self._get = read_version

    async def list(self, actor):
        records = await run_in_threadpool(self._list, deepcopy(actor))
        return [{"id": row["id"], "name": row.get("name", row["id"]),
                 "kind": "scene", "status": "published", "version": row["versionId"],
                 "versions": [row["versionId"]]} for row in deepcopy(records)]

    async def get(self, actor, identity, version):
        value = await run_in_threadpool(self._get, identity, version, deepcopy(actor))
        if value.get("scenarioId") != identity or value.get("versionId") != version:
            raise ValueError("official scene version identity differs")
        return deepcopy(value)
