"""Apply an explicit test plan from the isolated harness. Never loaded in production."""


def altered_bsm(plan, signed_batch, previous):
    """Only called at the isolated receiving boundary, before BSM validation."""
    who, kind, value = plan["vutId"], plan["kind"], plan["value"]
    original = signed_batch[who]
    changed = dict(original)
    if kind in ("position", "positionY", "speed", "timestamp"):
        field = {"position": "x", "positionY": "y", "speed": "speedMps", "timestamp": "timestampMs"}[kind]
        changed[field] = value
    elif kind == "delay":
        changed["timestampMs"] -= value
    elif kind == "conflict":
        other = next(row for v, row in signed_batch.items() if v != who)
        changed.update(x=other["x"], y=other["y"])
    elif kind == "duplicate":
        changed = previous[who]
    elif kind == "reorder":
        changed["seq"] -= 2
    elif kind in ("disconnect", "drop"):
        changed = None
    else:
        raise ValueError("unknown isolation plan")
    return {k: plan[k] for k in ("kind", "step", "value", "vutId")} | {"before": original, "after": changed}
