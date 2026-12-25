"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__frame_from_snapshot(_runtime):
    def _frame_from_snapshot(snap: dict) -> dict:
        """把一次引擎 snapshot 修剪为一帧回放记录（纯函数，可单测）。
    
        只保留回放所需的位姿/速度/遥测字段；事件、算法、传感器、BSM 计数等
        不入帧（事件随记录整体归档）。CARLA snapshot 没有 participants 键，
        用 .get 容错。
        """
        ego = snap.get('ego') or {}
        npcs = []
        for n in snap.get('npcs') or []:
            npcs.append({'id': n.get('id'), 'type': n.get('type'), 'x': n.get('x'), 'y': n.get('y'), 'yaw': n.get('yaw'), 'speed': n.get('speed'), 'length': n.get('length'), 'width': n.get('width'), 'color': n.get('color')})
        participants = []
        for p in snap.get('participants') or []:
            participants.append({'id': p.get('id'), 'kind': p.get('kind'), 'model': p.get('model'), 'x': p.get('x'), 'y': p.get('y'), 'yaw': p.get('yaw'), 'speed': p.get('speed'), 'behavior': p.get('behavior'), 'active': p.get('active'), 'finished': p.get('finished'), 'waypointIndex': p.get('waypointIndex'), 'triggerType': p.get('triggerType')})
        env = snap.get('environment') or {}
        traffic_light = snap.get('trafficLight') or {}
        return {'frameId': snap.get('frameId'), 'simTime': snap.get('simulationTime'), 'ego': {'x': ego.get('x'), 'y': ego.get('y'), 'yaw': ego.get('yaw'), 'speed': ego.get('speed'), 'steer': ego.get('steer'), 'throttle': ego.get('throttle'), 'brake': ego.get('brake'), 'gear': ego.get('gear'), 'accel': ego.get('accel')}, 'npcs': npcs, 'participants': participants, 'trafficLight': {'phase': traffic_light.get('phase'), 'timeInPhase': traffic_light.get('timeInPhase')}, 'collisions': snap.get('collisions', 0), 'nearMisses': snap.get('nearMisses', 0), 'environment': {'weather': env.get('weather'), 'friction': env.get('friction'), 'timeOfDay': env.get('timeOfDay'), 'rain': env.get('rain'), 'fog': env.get('fog'), 'snow': env.get('snow'), 'roadState': env.get('roadState'), 'clockTime': env.get('clockTime'), 'lighting': env.get('lighting')}}
    return _frame_from_snapshot


def bind__compute_replay_gaps(_runtime):
    def _compute_replay_gaps(frames: list[dict]) -> list[dict]:
        """从帧序列计算缺失帧段（纯函数，可单测）。
    
        帧按 frameId 递增；任意不连续处记一条 gap，含起止 frameId 与 simTime。
        连续无缺失返回 []。
        """
        gaps: list[dict] = []
        for prev, cur in zip(frames, frames[1:]):
            prev_id = prev.get('frameId')
            cur_id = cur.get('frameId')
            if isinstance(prev_id, int) and isinstance(cur_id, int) and (cur_id > prev_id + 1):
                gaps.append({'fromFrameId': prev_id + 1, 'toFrameId': cur_id - 1, 'fromSimTime': prev.get('simTime'), 'toSimTime': cur.get('simTime')})
        return gaps
    return _compute_replay_gaps


