# Legacy Website-to-API Compiler

Compile recorded browser sessions (`session.har`) into typed, zero-browser **FastAPI** REST endpoints and **Model Context Protocol (`/mcp`)** AI-agent tools—complete with automatic CSRF token chaining, secret scrubbing, and an interactive Studio dashboard.

## Architecture

```mermaid
flowchart LR
    A["Playwright HAR Capture<br/>(session.har)"] --> B["Noise Filter &<br/>CSRF / Param Inference"]
    B --> C["Scrubbed YAML IR<br/>(specs/*.yaml)"]
    C --> D["Jinja2 Codegen"]
    D --> E["Standalone FastAPI +<br/>FastMCP (/mcp)"]
    E --> F["httpx + selectolax<br/>Replay Engine"]
```

## Benchmarks

| Benchmark | Headless Playwright | Compiled HTTP Engine (`httpx` + `selectolax`) | Speedup |
| --- | ---: | ---: | ---: |
| **Live End-to-End HTTP Race (Studio)** | 2,889.08 ms | 178.34 ms | **16.2x faster** |
| **Local 10-Iteration Warm Microbenchmark** | 854.75 ms (avg) / 995.24 ms (p95) | 130.71 ms (avg) / 200.82 ms (p95) | **6.5x faster** |

## Key Engineering Features

- **Automatic CSRF & Hidden Token Chaining:** Detects `<input type="hidden">` and `<meta>` token dependencies across multi-step authenticated flows and injects fresh live tokens during HTTP replay.
- **Secret Scrubbing at Compile Time:** Sensitive parameters (`password`, `passwd`, `secret`, `token`, `key`) are redacted to `""` and `Cookie` / `Authorization` headers are stripped before saving `specs/*.yaml`.
- **Explicit Failure Diagnostics:** Maps authentication failures and unexpected `/login` redirects to `SessionExpiredError` (HTTP `401`), and broken table selectors or upstream errors to `SelectorDriftError` / `UpstreamResponseError` (HTTP `502`).
- **Dual REST + MCP Server Generation:** Every compiled workflow uses `FastMCP.from_fastapi(...)` to expose both typed OpenAPI REST endpoints and `/mcp` tools for AI agents.

## Quickstart

### 1. Interactive Studio UI

```bash
uv sync
uv run python -m compiler.cli studio --port 8080
# Open http://127.0.0.1:8080
```

### 2. Docker

```bash
docker compose up --build
```

### 3. CLI Workflow

```bash
# Inspect recorded HAR steps, inferred parameters, and table schema
uv run python -m compiler.cli inspect captures/session.har

# Compile HAR into a scrubbed YAML Workflow IR
uv run python -m compiler.cli compile-spec captures/session.har --name attendance --out specs/attendance.yaml

# Generate a standalone FastAPI + FastMCP service
uv run python -m compiler.cli generate specs/attendance.yaml --out generated/attendance_api.py

# Serve the generated REST + MCP API
uv run python -m compiler.cli serve specs/attendance.yaml --host 127.0.0.1 --port 8000
```

## MCP Tool Connection Example

Connect any MCP-compatible AI agent (Claude Desktop, Cursor, or `fastmcp.Client`) to the mounted `/mcp` endpoint:

```json
{
  "mcpServers": {
    "legacy-college-portal": {
      "url": "http://localhost:8000/mcp"
    }
  }
}
```
