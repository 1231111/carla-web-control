"""Native commands for NPCs owned by one explicit participant batch."""
import math


def blueprint_ids(library, pattern):
    """Every blueprint id matching one pattern, or [] when the library cannot enumerate."""
    filterer = getattr(library, "filter", None)
    if filterer is None:
        return []
    return sorted(blueprint.id for blueprint in filterer(pattern))


def missing_blueprint_message(library, plan):
    """Name the missing id and show same-family candidates; never substitute behind the user's back."""
    family = "walker.pedestrian.*" if plan.kind == "pedestrians" else "vehicle.*"
    ids = blueprint_ids(library, family)
    stem = ".".join(plan.blueprint.split(".")[:2]) + "."
    near = [item for item in ids if item.startswith(stem)] or ids
    sample = "、".join(near[:5]) if near else "网关暂未列出同类蓝图"
    return f"当前地图没有蓝图 {plan.blueprint}；可用示例：{sample}"


class CarlaParticipantAdapter:
    def __init__(self, carla, traffic_manager, port):
        self.carla = carla
        self.traffic_manager = traffic_manager
        self.port = port

    def spawn(self, batch, guard):
        plan, world = batch.command.plan, batch.world
        guard()
        library = world.get_blueprint_library()
        try:
            blueprint = library.find(plan.blueprint)
        except (RuntimeError, ValueError):
            # CARLA raises "blueprint 'x' not found" instead of returning None, so the
            # exact-id contract surfaces as a readable candidate list rather than an
            # English SDK traceback; the requested id is still never silently swapped.
            blueprint = None
        if blueprint is None or blueprint.id != plan.blueprint:
            raise ValueError(missing_blueprint_message(library, plan))
        pose = batch.ego.get_transform()
        batch.yaw = pose.rotation.yaw
        origin = world.get_map().get_waypoint(pose.location, project_to_road=False)
        if origin is None:
            raise ValueError("自车不在可确定的行车道上")
        tm = None
        if plan.kind == "traffic":
            guard()
            tm = self.traffic_manager()
            if tm is None or not callable(getattr(tm, "set_desired_speed", None)):
                raise RuntimeError("当前 Traffic Manager 不支持设置车辆目标车速")
            batch.traffic_manager = tm
        for index in range(plan.count):
            distance = plan.distanceM + index * plan.spacingM
            options = origin.next(distance)
            if len(options) != 1:
                raise ValueError(f"前方 {distance:g} m 没有唯一的道路位置")
            road = options[0].transform
            position = road.location + pose.get_right_vector() * getattr(plan, "lateralM", 0.)
            position.z += .5
            guard()
            actor = world.try_spawn_actor(blueprint, self.carla.Transform(position, road.rotation))
            if actor is None:
                raise ValueError(f"第 {index + 1} 个生成位置被占用或无法落地")
            batch.actors.append(actor)
            batch.spawned += 1
            if tm is not None:
                guard()
                actor.set_autopilot(True, self.port())
                guard()
                tm.set_desired_speed(actor, plan.speedKmh)

    def walk(self, actor, yaw, step):
        radians = math.radians(yaw + (step.headingDeg if step else 0.))
        control = self.carla.WalkerControl(direction=self.carla.Vector3D(math.cos(radians), math.sin(radians), 0.),
                                           speed=step.speedMps if step else 0.)
        actor.apply_control(control)
