<div align="center">

# Legacy Website-to-API Compiler

**Compile stateful legacy HTML portals into typed, zero-browser FastAPI REST endpoints and Model Context Protocol (`/mcp`) AI-agent tools.**

<p>
  <a href="https://legacy-website-to-api-compiler.onrender.com/">
    <img src="https://img.shields.io/badge/Live_Studio_Demo-Render-10b981?style=for-the-badge&logo=render&logoColor=white" alt="Live Studio Demo" />
  </a>
  <img src="https://img.shields.io/badge/Python-3.12+-3776ab?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/FastMCP-/mcp-6366f1?style=for-the-badge" alt="FastMCP" />
  <img src="https://img.shields.io/badge/Playwright-HAR_Capture-2ead33?style=for-the-badge&logo=playwright&logoColor=white" alt="Playwright" />
  <img src="https://img.shields.io/badge/httpx_+_selectolax-Zero--Browser_Replay-0ea5e9?style=for-the-badge" alt="httpx + selectolax" />
  <img src="https://img.shields.io/badge/Docker-Ready-2496ed?style=for-the-badge&logo=docker&logoColor=white" alt="Docker" />
</p>

<p>
  <a href="#-live-demo">Live Demo</a> &bull;
  <a href="#-architecture">Architecture</a> &bull;
  <a href="#-benchmarks">Benchmarks</a> &bull;
  <a href="#-quickstart">Quickstart</a> &bull;
  <a href="#-mcp-agent-integration">MCP Agent Integration</a>
</p>

</div>

> [!TIP]
> **Live Interactive Studio:** Try the compiler in your browser at **[https://legacy-website-to-api-compiler.onrender.com/](https://legacy-website-to-api-compiler.onrender.com/)** — switch between compiled workflows (`attendance`, `grades`), trigger a live **Headless Playwright vs. Compiled HTTP** speed race, simulate `502` selector drift / `401` session expiry, and inspect the generated YAML IR and FastAPI + FastMCP code.
> *(Hosted on Render's free tier: the instance sleeps after inactivity and takes ~30–45 seconds to wake on first request.)*

---

## ⚡ Live Demo

- **Studio Dashboard:** [https://legacy-website-to-api-compiler.onrender.com/](https://legacy-website-to-api-compiler.onrender.com/)
- **Interactive Speed Race:** Measures headless Chromium against the compiled `httpx` + `selectolax` pipeline against the same live Flask legacy portal.
- **Built-in Failure Diagnostics:** One-click buttons to trigger `SessionExpiredError` (`401`) and `SelectorDriftError` (`502`).

---

## 🏗️ Architecture

```mermaid
flowchart LR
    A["Playwright HAR Capture<br/>(session.har)"] --> B["Noise Filter &<br/>CSRF / Param Inference"]
    B --> C["Scrubbed YAML IR<br/>(specs/*.yaml)"]
    C --> D["Jinja2 Codegen"]
    D --> E["Standalone FastAPI +<br/>FastMCP (/mcp)"]
    E --> F["httpx + selectolax<br/>Replay Engine"]
```

<details>
<summary><strong>🔍 Runtime Execution, CSRF Chaining &amp; Fail-Fast Diagnostics (Sequence Diagram)</strong></summary>

```mermaid
sequenceDiagram
    autonumber
    participant Client as REST Client / MCP Agent
    participant API as Generated FastAPI + FastMCP
    participant Engine as httpx + selectolax Engine
    participant Portal as Legacy Web Portal

    Client->>API: POST /api/attendance (username, password, semester=4)
    API->>Engine: replay_spec(SPEC, params)
    Engine->>Portal: GET /login
    Portal-->>Engine: 200 OK (HTML with fresh hidden csrf_token)
    Engine->>Engine: Extract live csrf_token via selectolax
    Engine->>Portal: POST /login (username, password, live csrf_token)
    alt Invalid credentials or expired session
        Portal-->>Engine: 401 / 403 or 302 -> /login
        Engine-->>API: raise SessionExpiredError
        API-->>Client: HTTP 401 Unauthorized
    else Authenticated
        Portal-->>Engine: 302 -> /dashboard (Set-Cookie session)
        Engine->>Portal: GET /dashboard?semester=4 (with live Cookie)
        Portal-->>Engine: 200 OK (HTML table)
        Engine->>Engine: Parse table#attendance-table with selectolax
        alt Table selector missing
            Engine-->>API: raise SelectorDriftError
            API-->>Client: HTTP 502 Bad Gateway
        else Extracted typed JSON rows
            Engine-->>API: ReplayResult + ExtractionResult
            API-->>Client: HTTP 200 OK (typed JSON rows)
        end
    end
```

</details>

---

## 🚀 Benchmarks

Eliminating browser startup, DOM layout, and JavaScript execution cuts end-to-end latency by **up to 93.8%**:

| Benchmark | Headless Playwright | Compiled HTTP Engine (`httpx` + `selectolax`) | Speedup | Latency Reduction |
| --- | ---: | ---: | ---: | ---: |
| **Live End-to-End HTTP Race (Studio)** | 2,889.08 ms | 178.34 ms | **16.2x faster** | **93.8%** |
| **Local 10-Iteration Warm Microbenchmark** | 854.75 ms (avg) / 995.24 ms (p95) | 130.71 ms (avg) / 200.82 ms (p95) | **6.5x faster** | **84.7%** |

```text
Live End-to-End HTTP Race (Studio)
Playwright (Headless)  | ████████████████████████████████████████  2,889.08 ms
Compiled HTTP Engine   | ███                                         178.34 ms  (16.2x faster)

Local 10-Iteration Warm Microbenchmark (Avg)
Playwright (Headless)  | ████████████████████████████████████████    854.75 ms
Compiled HTTP Engine   | ██████                                      130.71 ms  (6.5x faster)
```

---

## 🛠️ Quickstart

<details open>
<summary><strong>1. Run the Studio UI Locally</strong></summary>

```bash
uv sync
uv run python -m compiler.cli studio --port 8080
# Open http://127.0.0.1:8080
```

</details>

<details>
<summary><strong>2. Run with Docker</strong></summary>

```bash
docker compose up --build
# Open http://127.0.0.1:8080
```

</details>

<details>
<summary><strong>3. Full Compiler CLI Pipeline</strong></summary>

```bash
# Inspect recorded HAR steps, auto-chained CSRF tokens, parameters, and table schema
uv run python -m compiler.cli inspect captures/session.har

# Compile HAR into a secret-scrubbed YAML Workflow IR
uv run python -m compiler.cli compile-spec captures/session.har --name attendance --out specs/attendance.yaml

# Generate a standalone FastAPI + FastMCP service
uv run python -m compiler.cli generate specs/attendance.yaml --out generated/attendance_api.py

# Serve the generated REST + MCP API
uv run python -m compiler.cli serve specs/attendance.yaml --host 127.0.0.1 --port 8000
```

</details>

---

## 🤖 MCP Agent Integration

Every compiled FastAPI service automatically mounts a **FastMCP** server at `/mcp` via `FastMCP.from_fastapi(...)`, exposing typed tools (`run_attendance`, `run_grades`) with full Pydantic parameter descriptions.

<details>
<summary><strong>Claude Desktop / Cursor MCP Client Config (<code>http://localhost:8000/mcp</code>)</strong></summary>

```json
{
  "mcpServers": {
    "legacy-college-portal": {
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

Or connect programmatically using `fastmcp.Client`:

```python
from fastmcp import Client

async with Client("http://localhost:8000/mcp") as client:
    tools = await client.list_tools()
    result = await client.call_tool(
        "run_attendance",
        {"username": "student1", "password": "pass123", "semester": 4},
    )
    print(result.structured_content)
```

</details>

---

## 📄 Inspect Scrubbed YAML IR

Sensitive parameters (`password`, `passwd`, `secret`, `token`, `key`) are automatically redacted to `""` and `Cookie` / `Authorization` headers are stripped before saving `specs/*.yaml`.

<details>
<summary><strong>Preview: <code>specs/attendance.yaml</code></strong></summary>

```yaml
name: attendance
version: 1.0.0
base_url: http://127.0.0.1:5001
endpoint_path: /api/attendance
parameters:
  - name: username
    location: form
    step_index: 1
    default_value: student1
    inferred_type: str
    is_sensitive: false
  - name: password
    location: form
    step_index: 1
    default_value: ''
    inferred_type: str
    is_sensitive: true
  - name: semester
    location: query
    step_index: 3
    default_value: '3'
    inferred_type: int
    is_sensitive: false
token_chains:
  - source_step: 0
    selector: input[type="hidden"][name="csrf_token"]
    target_field: csrf_token
extraction:
  table_selector: table#attendance-table
  row_selector: table#attendance-table tbody tr
  columns:
    - { index: 0, header: Code, key: code, inferred_type: str }
    - { index: 1, header: Subject, key: subject, inferred_type: str }
    - { index: 2, header: Semester, key: semester, inferred_type: int }
    - { index: 3, header: Attended, key: attended, inferred_type: int }
    - { index: 4, header: Total, key: total, inferred_type: int }
    - { index: 5, header: Percentage, key: percentage, inferred_type: str }
```

</details>

---

## 📁 Repository Architecture

<details>
<summary><strong>Project Directory Tree</strong></summary>

```text
legacy-website-to-api-compiler/
├── compiler/
│   ├── cli.py                     # Unified CLI (inspect, run, compile-spec, generate, serve, studio)
│   ├── recorder/
│   │   ├── capture.py             # Playwright HAR traffic recorder (service_workers="block")
│   │   ├── filter.py              # Static asset & analytics noise filter + base64 decoder
│   │   └── params.py              # Dynamic parameter & sensitive-field inference
│   ├── replay/
│   │   ├── engine.py              # Async httpx replay engine with live CSRF token chaining
│   │   ├── exceptions.py          # SessionExpiredError (401) & UpstreamResponseError (502)
│   │   └── extractor.py           # selectolax HTML-to-JSON table extractor & SelectorDriftError
│   ├── spec/
│   │   ├── models.py              # Pydantic v2 WorkflowSpec IR models
│   │   └── builder.py             # HAR -> scrubbed YAML IR compiler
│   └── codegen/
│       ├── generator.py           # Jinja2 FastAPI + FastMCP code generator
│       └── templates/
│           └── fastapi_app.py.j2  # Self-contained REST + /mcp service template
├── studio/
│   ├── server.py                  # Studio backend API + Playwright vs. Compiled race runner
│   └── static/index.html          # Dark-mode Studio dashboard UI
├── sandbox/
│   └── app.py                     # Local Flask legacy portal (/login, /dashboard, /grades)
├── specs/
│   ├── attendance.yaml            # Compiled attendance workflow IR
│   └── grades.yaml                # Compiled grades workflow IR
├── benchmarks/
│   └── compare_speed.py           # 10-iteration Playwright vs. Compiled benchmark
├── tests/                         # 33 unit, integration, MCP, security, and readiness tests
├── Dockerfile
├── docker-compose.yml
└── render.yaml
```

</details>
