"""Native commands for NPCs owned by one explicit participant batch."""
import math


class CarlaParticipantAdapter:
    def __init__(self, carla, traffic_manager, port):
        self.carla = carla
        self.traffic_manager = traffic_manager
        self.port = port

    def spawn(self, batch, guard):
        plan, world = batch.command.plan, batch.world
        guard()
        blueprint = world.get_blueprint_library().find(plan.blueprint)
        if blueprint is None or blueprint.id != plan.blueprint:
            raise ValueError(f"当前地图没有所选蓝图 {plan.blueprint}")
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
