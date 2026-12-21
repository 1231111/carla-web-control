import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.asset_routes import create_asset_router

def test_asset_gateway_requires_identity_and_preserves_platform_status():
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(409, json={"code":409,"message":"资产版本已变化","data":None})
    app=FastAPI(); app.include_router(create_asset_router('http://platform.invalid', 3, lambda:httpx.MockTransport(handler)))
    client=TestClient(app)
    assert client.get('/api/v1/scene-editor/assets').status_code == 401
    response=client.get('/api/v1/scene-editor/assets',headers={'X-AW-User':'operator'})
    assert response.status_code == 409 and response.json()['code'] == 409
    assert calls[0].headers['x-aw-user'] == 'operator'
