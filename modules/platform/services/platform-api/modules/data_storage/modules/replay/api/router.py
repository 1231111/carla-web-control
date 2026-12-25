"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/replays')
    async def list_replays():
        """回放列表：仅已归档（终态）Run 的摘要，按归档时间倒序。"""
        return _runtime.ok({'replays': _runtime.replay_store.list()})
    _runtime.list_replays = list_replays

    @router.get('/api/v1/replays/{run_id}')
    async def get_replay(run_id: str, fromFrame: int=_runtime.Query(0, ge=0), toFrame: int=_runtime.Query(_runtime.REPLAY_PAGE_SIZE - 1, ge=0)):
        """取一条回放记录（分页取帧：fromFrame/toFrame 为帧下标，含两端，
        单次上限 REPLAY_PAGE_SIZE 帧）。记录缺失 -> 404；损坏/越界 -> 400。"""
        try:
            record = _runtime.replay_store.load(run_id)
        except FileNotFoundError:
            raise _runtime.HTTPException(404, f'replay record not found: {run_id}')
        except ValueError as exc:
            raise _runtime.HTTPException(400, str(exc))
        frames = record.get('frames') or []
        total = len(frames)
        summary = _runtime.replay_summary(record)
        if 'simulationSnapshot' in record:
            summary['simulationSnapshot'] = record['simulationSnapshot']
        if not total and fromFrame == 0 and ((record.get('recording') or {}).get('source') == 'carla-gateway'):
            return _runtime.ok({**summary, 'events': record.get('events') or [], 'gaps': record.get('gaps') or [], 'frames': [], 'bodyVelocityAngles': [], 'fromFrame': 0, 'toFrame': -1, 'totalFrames': 0})
        if fromFrame >= total:
            raise _runtime.HTTPException(400, f'fromFrame {fromFrame} out of range (total frames: {total})')
        if toFrame < fromFrame:
            raise _runtime.HTTPException(400, f'toFrame {toFrame} must be >= fromFrame {fromFrame}')
        if toFrame - fromFrame + 1 > _runtime.REPLAY_PAGE_SIZE:
            raise _runtime.HTTPException(400, f'page too large: at most {_runtime.REPLAY_PAGE_SIZE} frames per call')
        end = min(toFrame, total - 1)
        page = frames[fromFrame:end + 1]
        if (record.get('recording') or {}).get('source') == 'carla-gateway':
            summary['bodyVelocityAngles'] = _runtime.replay_velocity_angles(record, page)
        return _runtime.ok({**summary, 'sampleRateHz': record.get('sampleRateHz'), 'events': record.get('events') or [], 'gaps': record.get('gaps') or [], 'frames': page, 'fromFrame': fromFrame, 'toFrame': end, 'totalFrames': total})
    _runtime.get_replay = get_replay

    @router.delete('/api/v1/replays/{run_id}')
    async def delete_replay(run_id: str):
        """删除一条回放归档（只删记录文件，不动场景与 Run 记录）。"""
        try:
            _runtime.data_plane.require_local_writer('replay delete')
        except PermissionError as exc:
            raise _runtime.HTTPException(409, str(exc))
        if not _runtime.replay_store.delete(run_id):
            raise _runtime.HTTPException(404, f'replay record not found: {run_id}')
        return _runtime.ok({'deleted': run_id})
    _runtime.delete_replay = delete_replay
    return router
