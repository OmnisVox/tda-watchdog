"""
Dashboard API Server
====================
FastAPI server that exposes the TDA monitoring state
via REST endpoints and WebSocket for real-time dashboard updates.
"""
import asyncio
import json
import time
from typing import Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from config import API_HOST, API_PORT, WS_UPDATE_INTERVAL

app = FastAPI(title="TDA Watchdog Dashboard API", version="0.1.0")

# CORS for local dashboard dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# These will be set by main.py when it starts the experiment
_monitor = None
_kill_switch = None
_steering = None
_experiment_state = {"status": "idle", "results": []}


def register_components(monitor, kill_switch, steering):
    """Register the core components with the API."""
    global _monitor, _kill_switch, _steering
    _monitor = monitor
    _kill_switch = kill_switch
    _steering = steering


# ─── REST Endpoints ──────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "timestamp": time.time()}


@app.get("/topology/latest")
async def topology_latest():
    """Get the most recent topological signatures for all layers."""
    if _monitor is None:
        return {"error": "Monitor not initialized"}
    return _monitor.get_latest()


@app.get("/topology/drift")
async def topology_drift(n: int = 50):
    """Get drift history."""
    if _monitor is None:
        return {"error": "Monitor not initialized"}
    return _monitor.get_drift_history(n=n)


@app.get("/killswitch/status")
async def killswitch_status():
    """Get kill switch status."""
    if _kill_switch is None:
        return {"error": "Kill switch not initialized"}
    return _kill_switch.get_status()


@app.get("/steering/status")
async def steering_status():
    """Get steering controller status."""
    if _steering is None:
        return {"error": "Steering not initialized"}
    return _steering.get_status()


@app.get("/experiment/status")
async def experiment_status():
    """Get experiment status."""
    return _experiment_state


@app.get("/snapshots")
async def list_snapshots():
    """List available topology snapshots."""
    if _monitor is None:
        return {"error": "Monitor not initialized"}
    return {
        "total": _monitor.state.total_snapshots,
        "in_memory": len(_monitor.state.snapshots),
        "recent": _monitor.state.snapshots[-5:] if _monitor.state.snapshots else [],
    }


class InferenceRequest(BaseModel):
    prompt: str
    condition: str = "vanilla"  # "vanilla" or "governed"
    max_tokens: int = 256
    temperature: float = 0.7


@app.post("/inference")
async def run_inference(req: InferenceRequest):
    """Run a single inference with TDA monitoring."""
    # This will be connected to the runners in main.py
    return {"error": "Not yet connected to inference engine"}


# ─── WebSocket for Real-Time Dashboard ───────────────────────────────

class ConnectionManager:
    """Manage WebSocket connections for dashboard clients."""

    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)

    async def broadcast(self, data: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(data)
            except Exception:
                pass


manager = ConnectionManager()


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    WebSocket endpoint for real-time dashboard updates.
    Pushes topology state, kill switch status, and drift data.
    """
    await manager.connect(websocket)
    try:
        while True:
            # Push current state to dashboard
            state = {
                "timestamp": time.time(),
                "topology": _monitor.get_latest() if _monitor else {},
                "drift": _monitor.get_drift_history(n=20) if _monitor else [],
                "kill_switch": _kill_switch.get_status() if _kill_switch else {},
                "steering": _steering.get_status() if _steering else {},
                "experiment": _experiment_state,
            }
            await websocket.send_json(state)
            await asyncio.sleep(WS_UPDATE_INTERVAL)
    except WebSocketDisconnect:
        manager.disconnect(websocket)


def start_server():
    """Start the API server (call from main.py)."""
    import uvicorn
    uvicorn.run(app, host=API_HOST, port=API_PORT)
