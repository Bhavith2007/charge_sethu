@echo off
cd /d %~dp0
if not exist backend\.env copy backend\.env.example backend\.env
if not exist frontend\dist ( cd frontend && call npm install && call npm run build && cd .. )
cd backend
pip install -r requirements.txt -q
uvicorn app.main:app --host 0.0.0.0 --port 8000
