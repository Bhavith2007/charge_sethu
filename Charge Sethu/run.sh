#!/usr/bin/env bash
# One-command start: builds the frontend if needed, then serves everything on http://localhost:8000
set -e
cd "$(dirname "$0")"
[ -f backend/.env ] || cp backend/.env.example backend/.env
if [ ! -d frontend/dist ]; then (cd frontend && npm install && npm run build); fi
cd backend
pip install -r requirements.txt -q
uvicorn app.main:app --host 0.0.0.0 --port 8000
