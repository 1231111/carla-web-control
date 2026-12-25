"""Only native control dispatch for Run actors, including safety and cleanup."""

class ActorScheduler:
    """Aggregate all vehicle and walker actions before a single non-ticking write."""
    def __init__(self, guard, carla=None, apply_batch=None):
        self.guard, self.carla, self.batch = guard, carla, apply_batch

    def dispatch(self, vehicles, participants=()):
        rows = [(a, c, False) for a, c in vehicles] + list(participants)
        if not rows:
            return
        identities = set()
        for actor, control, walker in rows:
            if actor.id in identities:
                raise ValueError("Multiple controllers for one actor in the same frame")
            identities.add(actor.id)
            if not walker:
                for key, low in (("steer", -1), ("brake", 0), ("throttle", 0)):
                    value = getattr(control, key, None)
                    if isinstance(control, dict):
                        value = control[key]
                    if type(value) not in (int, float) or not low <= value <= 1:
                        raise ValueError("Invalid native vehicle action")
        if self.batch is None:
            for actor, control, _ in rows:
                self.guard()
                actor.apply_control(control)
            return
        native = self.carla.command
        commands = [(native.ApplyWalkerControl if walker else native.ApplyVehicleControl)(a.id, c)
                    for a, c, walker in rows]
        self.guard()
        replies = self.batch(commands, False)
        if len(replies) != len(commands) or any(r.error for r in replies):
            raise RuntimeError("Incomplete native fleet control batch")
