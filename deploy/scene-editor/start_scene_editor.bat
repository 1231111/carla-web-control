@echo off
rem 场景编辑独立模块：编辑服务 8010 + 编辑前端 5174
start "scene-editor-service" cmd /k "cd /d %~dp0..\..\services\scene-editor-service && python -m uvicorn app.main:app --port 8010"
start "scene-editor-web" cmd /k "cd /d %~dp0..\..\apps\scene-editor && npm run dev"
