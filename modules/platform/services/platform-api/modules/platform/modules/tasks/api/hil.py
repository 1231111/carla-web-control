"""Authenticated facade of the independently deployed HIL gateway."""
from fastapi import APIRouter, Request, HTTPException
from starlette.concurrency import run_in_threadpool
from cluster_runtime.exam_contracts import identifier
from cluster_runtime.transport import Endpoint
from .exam_http import configuration_body


def build_hil_router(runtime,endpoint=None):
    router=APIRouter(prefix="/api/v1/hil",tags=["硬件在环"])

    async def call(request,method,path,payload=None,*,admin=False,parse_body=False,identity=None):
        actor=await run_in_threadpool(runtime.principal_from_request,request,runtime.users)
        if actor is None: raise HTTPException(401,"请先登录")
        if admin and actor["role"]!="admin": raise HTTPException(403,"设备和信号映射由管理员登记")
        if method!="GET" and actor["role"] not in {"admin","operator"}: raise HTTPException(403,"当前账户没有台架操作权限")
        if identity is not None:
            try: identifier(identity)
            except ValueError: raise HTTPException(422,"台架设备或会话编号无效") from None
        if parse_body: payload=await configuration_body(request)
        def perform():
            port=endpoint or Endpoint.from_env("AW_HIL_HIL_GATEWAY")
            try:return port.json(method,"/internal/v1/hil/"+path,payload,timeout=10,max_bytes=1024*1024)
            finally:
                if endpoint is None:port.close()
        try: value=await run_in_threadpool(perform)
        except (ConnectionError,OSError,ValueError): raise HTTPException(503,"台架网关未就绪，请核查部署配置与连接") from None
        return runtime.ok(value)

    @router.get("/devices")
    async def devices(request:Request): return await call(request,"GET","devices")

    @router.post("/devices")
    async def register(request:Request): return await call(request,"POST","devices",admin=True,parse_body=True)

    @router.post("/devices/{device_id}/check")
    async def check(device_id:str,request:Request):
        return await call(request,"POST",f"devices/{device_id}/check",{},identity=device_id)

    @router.get("/signal-maps")
    async def maps(request:Request): return await call(request,"GET","signal-maps")

    @router.post("/signal-maps")
    async def mapping(request:Request): return await call(request,"POST","signal-maps",admin=True,parse_body=True)

    @router.get("/monitoring")
    async def monitoring(request:Request): return await call(request,"GET","monitoring")

    @router.post("/sessions/{session_id}/emergency-stop")
    async def stop(session_id:str,request:Request):
        return await call(request,"POST",f"sessions/{session_id}/emergency-stop",parse_body=True,identity=session_id)

    return router
