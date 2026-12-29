"""Read-only resource/ActorAsset projections; no writable store is exported."""
from copy import deepcopy
import re


def exact_integer_version(value):
    if type(value) is not str or not re.fullmatch(r"[1-9][0-9]{0,9}", value):
        raise ValueError("resource/actor-asset version must be a positive exact integer")
    return int(value)


def versions_of(record):
    versions = [record["version"], *(row["version"] for row in record.get("history", []))]
    if any(type(value) is not int or value < 1 for value in versions) or len(set(versions)) != len(versions):
        raise ValueError("resource has invalid or repeated version identities")
    return sorted(versions)


class ResourceReadPort:
    def __init__(self, list_records, read_record):
        self.list_records = list_records
        self.read_record = read_record

    async def list(self, actor):
        rows = (await self.list_records(type=None))["data"]["resources"]
        return [{"id": row["id"], "name": row.get("name", row["id"]),
                 "kind": row["type"], "status": row.get("status", "unknown"),
                 "version": row["version"], "versions": versions_of(row),
                 "updatedAt": row.get("updatedAt")} for row in deepcopy(rows)
                if row.get("type") != "actor-asset"]

    async def get(self, actor, identity, version):
        number = exact_integer_version(version)
        row = deepcopy((await self.read_record(identity))["data"])
        if row.get("id") != identity or row.get("type") == "actor-asset":
            raise FileNotFoundError(identity)
        versions_of(row)
        if number == row["version"]:
            return row
        for historical in row.get("history", []):
            if historical["version"] == number:
                return {"id": identity, "type": row["type"], "version": number,
                        "config": deepcopy(historical["config"]),
                        "updatedAt": historical.get("updatedAt"), "historical": True}
        raise FileNotFoundError("exact resource version not found")


class ActorAssetReadPort:
    def __init__(self, list_records, read_version, public_record):
        self._list = list_records
        self._get = read_version
        self._public = public_record

    async def list(self, actor):
        return [{"id": row["assetId"], "name": row.get("name", row["assetId"]),
                 "kind": row["config"]["kind"], "status": row["status"],
                 "version": row["version"], "versions": versions_of(row),
                 "updatedAt": row.get("updatedAt")} for row in deepcopy(self._list())]

    async def get(self, actor, identity, version):
        number = exact_integer_version(version)
        row = self._public(self._get(identity, number))
        if row.get("assetId") != identity or row.get("version") != number:
            raise ValueError("ActorAsset exact version identity differs")
        return deepcopy(row)
