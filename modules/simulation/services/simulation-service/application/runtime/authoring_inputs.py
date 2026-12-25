"""One lease's immutable, bounded preparation inputs; never a scene store."""
from copy import deepcopy
from hashlib import sha256
import json
import re

MAX_PLAN_BYTES = 4 * 1024 * 1024
MAX_ROAD_BYTES = 2 * 1024 * 1024
SHA = re.compile(r"^[0-9a-f]{64}$")


class AuthoringInputError(ValueError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _unique(pairs):
    output = {}
    for key, value in pairs:
        if key in output:
            raise AuthoringInputError("Preparation plan has duplicate fields")
        output[key] = value
    return output


class AuthoringInputs:
    def __init__(self, plan_hash):
        if type(plan_hash) is not str or not SHA.fullmatch(plan_hash):
            raise AuthoringInputError("Preparation plan hash is invalid")
        self.plan_hash = plan_hash
        self._plan, self._plan_raw, self._road, self._road_hash = None, None, None, None

    def stage(self, digest, kind, raw):
        if kind not in ("plan", "road") or type(digest) is not str or not SHA.fullmatch(digest):
            raise AuthoringInputError("Preparation input kind or digest is invalid")
        limit = MAX_PLAN_BYTES if kind == "plan" else MAX_ROAD_BYTES
        if type(raw) is not bytes or not 0 < len(raw) <= limit:
            raise AuthoringInputError("Preparation input is empty or exceeds its original byte budget")
        if sha256(raw).hexdigest() != digest:
            raise AuthoringInputError("Preparation input bytes do not match the requested digest")
        replayed = False
        if kind == "plan":
            if digest != self.plan_hash:
                raise AuthoringInputError("Preparation plan differs from the immutable lease binding")
            try:
                plan = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                                  parse_constant=lambda _: (_ for _ in ()).throw(AuthoringInputError("Nonfinite plan")))
                if canonical(plan) != raw:
                    raise AuthoringInputError("Preparation plan must use canonical platform bytes")
            except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
                raise AuthoringInputError("Preparation plan is not bounded canonical finite JSON") from exc
            if (type(plan) is not dict or plan.get("schemaVersion") not in {"aw-hil.authoring-plan/1", "aw-hil.authoring-plan/2"}
                    or type(plan.get("road")) is not dict or type(plan["road"].get("fileSha256")) is not str
                    or not SHA.fullmatch(plan["road"]["fileSha256"])):
                raise AuthoringInputError("Preparation plan needs its version and exact road digest")
            if self._plan_raw is not None:
                if self._plan_raw != raw:
                    raise AuthoringInputError("Preparation plan cannot be replaced")
                replayed = True
            else:
                self._plan, self._plan_raw, self._road_hash = deepcopy(plan), bytes(raw), plan["road"]["fileSha256"]
        else:
            if self._plan is None:
                raise AuthoringInputError("Stage the exact plan before its road")
            if digest != self._road_hash:
                raise AuthoringInputError("Preparation road differs from the frozen plan")
            declared_bytes = self._plan["road"].get("bytes")
            if declared_bytes is not None and (type(declared_bytes) is not int or declared_bytes != len(raw)):
                raise AuthoringInputError("Preparation road byte length differs from the frozen plan")
            if self._road is not None:
                if self._road != raw:
                    raise AuthoringInputError("Preparation road cannot be replaced")
                replayed = True
            else:
                self._road = bytes(raw)
        return {"kind": kind, "sha256": digest, "bytes": len(raw), "stored": True, "replayed": replayed}

    def read(self):
        if self._plan is None or self._road is None:
            raise AuthoringInputError("Preparation plan and road have not both been staged")
        if sha256(self._plan_raw).hexdigest() != self.plan_hash or sha256(self._road).hexdigest() != self._road_hash:
            raise AuthoringInputError("Preparation inputs changed after admission")
        return {"plan": deepcopy(self._plan), "planRaw": bytes(self._plan_raw), "road": bytes(self._road),
                "planHash": self.plan_hash, "roadSha256": self._road_hash}
