"""Dummy e-commerce APIs with a failure-simulation switch.

Run:  uvicorn dummy_apis.app:app --port 8001

Five safe GET endpoints (no orders are created, no payments are processed):
    /api/login  /api/products  /api/orders  /api/payments  /api/customers

Each API has a "mode" stored in a JSON file, so behaviour can be changed at
runtime without touching code:
    normal    -> 200 with a small JSON body
    error500  -> HTTP 500 Internal Server Error
    slow      -> 200, but only after SLOW_DELAY_SECONDS
    timeout   -> hangs for TIMEOUT_DELAY_SECONDS (longer than any monitor timeout)
    offline   -> the connection is dropped without a valid HTTP response

Change modes from the admin page (/admin), the JSON endpoint
(POST /admin/mode) or the CLI script scripts/simulate.py.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

API_NAMES = ["login", "products", "orders", "payments", "customers"]
MODES = ["normal", "error500", "slow", "timeout", "offline"]

STATE_FILE = Path(os.getenv("SIM_STATE_FILE", Path(__file__).with_name("sim_state.json")))
SLOW_DELAY_SECONDS = float(os.getenv("SLOW_DELAY_SECONDS", "3"))
TIMEOUT_DELAY_SECONDS = float(os.getenv("TIMEOUT_DELAY_SECONDS", "120"))

_lock = threading.Lock()

SAMPLE_DATA = {
    "login": {"service": "login", "status": "ok", "message": "Auth service healthy"},
    "products": {"items": [{"id": 1, "name": "Laptop", "price": 54999},
                           {"id": 2, "name": "Headphones", "price": 1999}]},
    "orders": {"service": "orders", "status": "ok", "open_orders": 12},
    "payments": {"service": "payments", "status": "ok", "gateway": "reachable"},
    "customers": {"customers": [{"id": 101, "name": "Asha"}, {"id": 102, "name": "Ravi"}]},
}


# ---------------------------------------------------------------- state file
def load_state() -> dict[str, str]:
    with _lock:
        try:
            data = json.loads(STATE_FILE.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            data = {}
    return {name: data.get(name, "normal") if data.get(name) in MODES else "normal"
            for name in API_NAMES}


def save_state(state: dict[str, str]) -> None:
    with _lock:
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2))
        tmp.replace(STATE_FILE)


def set_mode(api: str, mode: str) -> dict[str, str]:
    if api not in API_NAMES:
        raise ValueError(f"unknown api '{api}'")
    if mode not in MODES:
        raise ValueError(f"unknown mode '{mode}'")
    state = load_state()
    state[api] = mode
    save_state(state)
    return state


# ---------------------------------------------------------------- FastAPI app
fastapi_app = FastAPI(title="Dummy E-commerce APIs")


def _make_endpoint(name: str):
    async def endpoint():
        mode = load_state()[name]
        if mode == "error500":
            return JSONResponse({"error": "Internal Server Error", "service": name}, status_code=500)
        if mode == "slow":
            await asyncio.sleep(SLOW_DELAY_SECONDS)
        elif mode == "timeout":
            await asyncio.sleep(TIMEOUT_DELAY_SECONDS)
        return SAMPLE_DATA[name]

    endpoint.__name__ = f"{name}_endpoint"
    return endpoint


for _name in API_NAMES:
    fastapi_app.add_api_route(f"/api/{_name}", _make_endpoint(_name), methods=["GET", "HEAD"])


class ModeChange(BaseModel):
    api: str
    mode: str


@fastapi_app.get("/admin/state")
def get_state():
    return load_state()


@fastapi_app.post("/admin/mode")
def change_mode(change: ModeChange):
    try:
        return set_mode(change.api, change.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@fastapi_app.post("/admin/reset")
def reset_all():
    state = {name: "normal" for name in API_NAMES}
    save_state(state)
    return state


@fastapi_app.get("/admin", response_class=HTMLResponse)
def admin_page():
    return ADMIN_HTML


ADMIN_HTML = """<!doctype html><html><head><meta charset="utf-8">
<title>Failure Simulator</title>
<style>
 body{font-family:system-ui,sans-serif;max-width:760px;margin:40px auto;color:#222}
 table{border-collapse:collapse;width:100%} td,th{padding:10px;border-bottom:1px solid #ddd;text-align:left}
 button{margin:2px;padding:6px 10px;border:1px solid #bbb;border-radius:6px;background:#fafafa;cursor:pointer}
 button.on{background:#1f6feb;color:#fff;border-color:#1f6feb}
 .hint{color:#666;font-size:14px}
</style></head><body>
<h1>Dummy API failure simulator</h1>
<p class="hint">Click a mode to change how an API responds. Takes effect on the next request.</p>
<table id="t"><tr><th>API</th><th>Mode</th></tr></table>
<p><button onclick="resetAll()">Reset all to normal</button></p>
<script>
const MODES = %MODES%;
async function load(){
  const s = await (await fetch('/admin/state')).json();
  const t = document.getElementById('t');
  t.innerHTML = '<tr><th>API</th><th>Mode</th></tr>';
  for (const [api, mode] of Object.entries(s)) {
    const btns = MODES.map(m => `<button class="${m===mode?'on':''}" onclick="setMode('${api}','${m}')">${m}</button>`).join('');
    t.insertAdjacentHTML('beforeend', `<tr><td>/api/${api}</td><td>${btns}</td></tr>`);
  }
}
async function setMode(api, mode){
  await fetch('/admin/mode',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({api,mode})});
  load();
}
async function resetAll(){ await fetch('/admin/reset',{method:'POST'}); load(); }
load();
</script></body></html>""".replace("%MODES%", json.dumps(MODES))


# ---------------------------------------------------------------- offline mode
class OfflineSimulator:
    """ASGI wrapper that makes an API look 'offline'.

    For an API in offline mode it starts a response that promises a body and
    then aborts, so the server closes the TCP connection mid-response. The
    client sees a connection error (no usable HTTP response), the same as when
    a real service crashes or its host is unreachable.
    """

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/api/"):
            name = scope["path"].split("/")[2]
            if name in API_NAMES and load_state()[name] == "offline":
                await send({"type": "http.response.start", "status": 200,
                            "headers": [(b"content-length", b"1000")]})
                raise ConnectionAbortedError(f"simulated offline: {name}")
        await self.inner(scope, receive, send)


app = OfflineSimulator(fastapi_app)
