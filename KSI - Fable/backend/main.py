"""
KSI backend entrypoint.

Run with:
    uv run uvicorn backend.main:app --reload
or:
    python -m backend.main
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .agent import Agent
from .config import settings

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="KSI")
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/")
async def index():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await websocket.accept()
    agent: Agent | None = None

    async def emit(event: dict) -> None:
        await websocket.send_text(json.dumps(event))

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await emit({"type": "error", "message": "invalid JSON from client"})
                continue

            msg_type = msg.get("type")

            if msg_type == "config":
                provider_name = msg.get("provider", "gemini")
                api_key = msg.get("api_key") or (
                    settings.gemini_api_key if provider_name == "gemini"
                    else settings.groq_api_key)
                model = msg.get("model") or (
                    settings.default_gemini_model if provider_name == "gemini"
                    else settings.default_groq_model)
                if not api_key:
                    await emit({"type": "error",
                                "message": "No API key configured for this provider."})
                    continue
                agent = Agent(provider_name, api_key, model)
                await emit({"type": "config_ok", "provider": provider_name, "model": model})

            elif msg_type == "user_message":
                if agent is None:
                    await emit({"type": "error",
                                "message": "Set up your API provider first (left sidebar)."})
                    continue
                await agent.handle_user_message(msg.get("content", ""), emit)

            elif msg_type == "reset":
                agent = None
                await emit({"type": "reset_ok"})

            else:
                await emit({"type": "error", "message": f"unknown message type '{msg_type}'"})

    except WebSocketDisconnect:
        pass


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host=settings.host, port=settings.port, reload=True)
