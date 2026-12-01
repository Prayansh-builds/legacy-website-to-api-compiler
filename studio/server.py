from __future__ import annotations

from pathlib import Path
import os
import socket
import threading
import time
from typing import Any
from urllib.parse import urlparse, urlunparse

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import httpx
from playwright.async_api import async_playwright
from pydantic import BaseModel, Field
from werkzeug.serving import make_server

from compiler.codegen.generator import render_fastapi_code
from compiler.replay.engine import replay_spec
from compiler.replay.exceptions import SessionExpiredError, UpstreamResponseError
from compiler.replay.extractor import SelectorDriftError
from compiler.spec.builder import load_spec_yaml
from compiler.spec.models import WorkflowSpec
from sandbox.app import create_app

SPECS_DIR = Path("specs")
STATIC_DIR = Path(__file__).resolve().parent / "static"


class AsyncWSGITransport(httpx.AsyncBaseTransport):
    """Bridge httpx.WSGITransport for async replay against in-process Flask."""

    def __init__(self, wsgi_transport: httpx.WSGITransport) -> None:
        self._wsgi = wsgi_transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        resp = self._wsgi.handle_request(request)
        body = resp.read()
        resp.close()
        return httpx.Response(
            status_code=resp.status_code,
            headers=resp.headers,
            content=body,
            request=request,
        )


class StudioRunRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)
    simulate_drift: bool = False


class StudioRaceRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)


_server_lock = threading.Lock()
_live_sandbox_url: str | None = None


def _ensure_live_sandbox() -> str:
    global _live_sandbox_url
    with _server_lock:
        if _live_sandbox_url is not None:
            return _live_sandbox_url

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])

        base_url = f"http://127.0.0.1:{port}"
        srv = make_server("127.0.0.1", port, create_app())
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()

        deadline = time.perf_counter() + 5.0
        while time.perf_counter() < deadline:
            try:
                if httpx.get(f"{base_url}/login", timeout=1.0).status_code == 200:
                    _live_sandbox_url = base_url
                    return base_url
            except httpx.HTTPError:
                time.sleep(0.05)
        raise RuntimeError(f"Sandbox server failed to start on {base_url}")


def _load_spec_or_404(spec_name: str) -> tuple[Path, WorkflowSpec]:
    spec_path = SPECS_DIR / f"{spec_name}.yaml"
    if not spec_path.exists():
        raise HTTPException(status_code=404, detail=f"Spec '{spec_name}' not found.")
    return spec_path, load_spec_yaml(spec_path)


def _rewrite_spec_origin(spec: WorkflowSpec, new_base_url: str) -> WorkflowSpec:
    target = urlparse(new_base_url)
    updated_steps = []
    for step in spec.steps:
        parsed = urlparse(step.url)
        rebuilt = urlunparse((
            target.scheme,
            target.netloc,
            parsed.path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        ))
        updated_steps.append(step.model_copy(update={"url": rebuilt}))
    return spec.model_copy(update={"base_url": new_base_url, "steps": updated_steps})


async def _run_playwright_workflow(base_url: str, spec_name: str, params: dict[str, Any]) -> float:
    username = str(params.get("username") or "student1")
    password = str(params.get("password") or "pass123")

    t0 = time.perf_counter()
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        try:
            context = await browser.new_context()
            page = await context.new_page()
            await page.goto(f"{base_url}/login", wait_until="domcontentloaded")
            await page.fill('input[name="username"]', username)
            await page.fill('input[name="password"]', password)
            await page.click('button[type="submit"]')
            await page.wait_for_url("**/dashboard")

            if spec_name == "grades":
                term = str(params.get("term") or "2026")
                await page.goto(f"{base_url}/grades?term={term}", wait_until="domcontentloaded")
                await page.locator("#grades-table tbody tr").all_inner_texts()
            else:
                semester = str(params.get("semester") or "3")
                await page.goto(f"{base_url}/dashboard?semester={semester}", wait_until="domcontentloaded")
                await page.locator("#attendance-table tbody tr").all_inner_texts()
            await context.close()
        finally:
            await browser.close()
    return (time.perf_counter() - t0) * 1000.0


app = FastAPI(title="Legacy Web-to-API Studio", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def studio_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/studio/specs")
async def list_specs() -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for path in sorted(SPECS_DIR.glob("*.yaml")):
        spec = load_spec_yaml(path)
        summaries.append({
            "name": spec.name,
            "endpoint_path": spec.endpoint_path,
            "base_url": spec.base_url,
            "step_count": len(spec.steps),
            "parameters": [p.model_dump(mode="json") for p in spec.parameters],
            "token_chains": [c.model_dump(mode="json") for c in spec.token_chains],
            "extraction": spec.extraction.model_dump(mode="json"),
        })
    return summaries


@app.get("/api/studio/code/{spec_name}")
async def get_spec_code(spec_name: str) -> dict[str, str]:
    spec_path, spec = _load_spec_or_404(spec_name)
    return {
        "name": spec.name,
        "yaml": spec_path.read_text(encoding="utf-8"),
        "python": render_fastapi_code(spec),
    }


@app.post("/api/studio/run/{spec_name}")
async def run_studio_workflow(spec_name: str, payload: StudioRunRequest) -> dict[str, Any]:
    _, spec = _load_spec_or_404(spec_name)
    if payload.simulate_drift:
        spec.extraction.table_selector = "table#drifted-selector"

    transport = AsyncWSGITransport(httpx.WSGITransport(app=create_app()))
    try:
        replay_res, extract_res = await replay_spec(spec, params=payload.params, transport=transport)
    except SessionExpiredError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (SelectorDriftError, UpstreamResponseError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "status": "ok",
        "elapsed_ms": replay_res.total_elapsed_ms,
        "row_count": extract_res.row_count,
        "rows": extract_res.rows,
        "source_url": spec.steps[-1].url if spec.steps else spec.base_url,
    }


@app.post("/api/studio/race/{spec_name}")
async def race_studio_workflow(spec_name: str, payload: StudioRaceRequest) -> dict[str, Any]:
    _, spec = _load_spec_or_404(spec_name)
    live_url = _ensure_live_sandbox()
    live_spec = _rewrite_spec_origin(spec, live_url)

    race_params = dict(payload.params)
    if not race_params.get("password"):
        race_params["password"] = "pass123"
    if not race_params.get("username"):
        race_params["username"] = "student1"

    t0 = time.perf_counter()
    try:
        _, extract_res = await replay_spec(live_spec, params=race_params)
    except SessionExpiredError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (SelectorDriftError, UpstreamResponseError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    compiled_ms = (time.perf_counter() - t0) * 1000.0

    playwright_ms = await _run_playwright_workflow(live_url, spec.name, race_params)
    speedup = round(playwright_ms / compiled_ms, 2) if compiled_ms > 0 else 0.0

    return {
        "spec_name": spec.name,
        "compiled_ms": round(compiled_ms, 2),
        "playwright_ms": round(playwright_ms, 2),
        "speedup_factor": speedup,
        "row_count": extract_res.row_count,
        "rows": extract_res.rows,
    }


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run("studio.server:app", host=host, port=port)
