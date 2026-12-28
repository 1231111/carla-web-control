"""mTLS service API, with hardware checks off the event loop."""
import asyncio
from fastapi import HTTPException,Request
from starlette.concurrency import run_in_threadpool
from cluster_runtime.exam_contracts import ContractError,MAX_FRAME_BYTES
from cluster_runtime.transport import strict_json

PREFIX='/internal/v1/hil'
async def payload(request):
    if request.headers.getlist('content-type')!=['application/json']or'content-encoding'in request.headers:raise HTTPException(415,'uncompressed JSON required')
    lengths=request.headers.getlist('content-length')
    if len(lengths)!=1 or not lengths[0].isdecimal():raise HTTPException(400,'single content length required')
    size=int(lengths[0])
    if not 0<size<=MAX_FRAME_BYTES:raise HTTPException(413,'bounded payload required')
    raw=bytearray()
    async with asyncio.timeout(2):
        async for part in request.stream():
            if len(raw)+len(part)>size:raise HTTPException(413,'length mismatch')
            raw.extend(part)
    if len(raw)!=size:raise HTTPException(400,'truncated JSON')
    try:return strict_json(bytes(raw))
    except ValueError:raise HTTPException(400,'strict JSON required')from None
async def call(function,*args):
    try:return await run_in_threadpool(function,*args)
    except KeyError:raise HTTPException(404,'device/session/map not found')from None
    except ContractError as e:raise HTTPException(422,{'code':e.code,'message':e.detail})from None
    except (ValueError,TypeError) as e:raise HTTPException(422,str(e)[:1024])from None

def add_device_routes(app,devices):
    app.state.hil_devices=devices
    @app.get(PREFIX+'/devices')
    async def list_devices():return {'devices':await call(devices.list_devices)}
    @app.post(PREFIX+'/devices')
    async def register(request:Request):return await call(devices.register,await payload(request))
    @app.get(PREFIX+'/devices/{identity}')
    async def get(identity:str):return await call(devices.get,identity)
    @app.post(PREFIX+'/devices/{identity}/check')
    async def check(identity:str):return await call(devices.check,identity)
    @app.post(PREFIX+'/devices/{identity}/bind')
    async def bind(identity:str,request:Request):
        body=await payload(request)
        if set(body)!={'runId'}:raise HTTPException(422,'runId required')
        return await call(devices.bind,identity,body['runId'])
    @app.get(PREFIX+'/signal-maps')
    async def maps():return {'signalMaps':list(devices.mappings.values())}
    @app.post(PREFIX+'/signal-maps')
    async def mapping(request:Request):return await call(devices.add_mapping,await payload(request))
    @app.post(PREFIX+'/sessions/{identity}/frame')
    async def frame(identity:str,request:Request):return await call(devices.frame,identity,await payload(request))
    @app.post(PREFIX+'/sessions/{identity}/release')
    async def release(identity:str):return await call(devices.release,identity)
    @app.post(PREFIX+'/sessions/{identity}/emergency-stop')
    async def stop(identity:str,request:Request):
        body=await payload(request)
        if set(body)!={'reason'}or not isinstance(body['reason'],str)or not 1<=len(body['reason'])<=256:raise HTTPException(422,'bounded reason required')
        return await call(devices.emergency_stop,identity,body['reason'])
    @app.get(PREFIX+'/monitoring')
    async def monitor():return {'actions':await call(devices.monitor)}
    @app.on_event('startup')
    async def startup():
        async def watch():
            while True:
                await asyncio.sleep(.02);await run_in_threadpool(devices.monitor)
        app.state.hil_watchdog=asyncio.create_task(watch())
    @app.on_event('shutdown')
    async def shutdown():
        task=getattr(app.state,'hil_watchdog',None)
        if task is not None:
            task.cancel()
            try:await task
            except asyncio.CancelledError:pass
        await run_in_threadpool(devices.close)
