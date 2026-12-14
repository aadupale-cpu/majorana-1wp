# System Architecture & API Contract

## 1. Cold Drive vs. Hot Local SSD Split
- **Cold Drive (`/content/drive/MyDrive/colab_agent_workspace`)**: Durable storage for configs (`models.json`, `repos.json`), bare Git mirrors (`repos/*.git`), compiled CUDA engine tarballs (`engines/`), Agent OS profiles (`profiles/`), `events.jsonl`, task state (`runs/state/`), Proof Packets (`runs/proofs/`), proposals (`runs/proposals/`), and `factory/rules/AGENTS_LEARNED.md`.
- **Hot Local SSD (`/content/hot`)**: Fast ephemeral execution space for active Git worktrees (`repos/<name>`), local `pnpm` store (`.pnpm-store`), unpacked LLM binaries, and local `Majorana-1.gguf` weights.

## 2. Deterministic `foreman.py` State Machine
Every task transitions cleanly through six auditable stages, emitting JSON lines to `runs/events.jsonl`:

```text
queued -> injecting -> coding -> coded -> verifying -> verified -> inspecting -> await_approval -> merged
                          ^                     |                       |               |
                          +---- gate_failed ----+--- inspector_failed --+               +--> blocked (reject)
```

### Event Schema (`events.jsonl`)
```json
{
  "ts": "2026-12-15T03:00:00Z",
  "task_id": "task-001",
  "stage": "await_approval",
  "latency_ms": 480,
  "attempt": 1,
  "detail": "Inspector PASS — awaiting HITL Merge Gate approval",
  "payload": { "verdict": "...", "proof": {}, "diff": "..." }
}
```

## 3. 1-to-1 Kintsugi Agent Valley Choreography

| `events.jsonl` Stage | Sanctuary Landmark | Specialist Agent | Animation & Trail |
| --- | --- | --- | --- |
| `queued`, `injecting`, `discovering`, `shaping` | Archive Pagoda | Shiranui (`geisha`) | Reading `idle` / gold trail |
| `coding`, `coded` | Build Forge | Baiken (`samurai`) | Forging `attack` → `greeting` burst on `coded` |
| `verifying`, `verified`, `gate_failed` | Auditor Tower | Yuzuriha (`ninja`) | Audit `attack` → matcha burst on `verified` / vermilion retry trail to Forge on `gate_failed` |
| `inspecting`, `inspector_failed`, `switching_model` | Hot SSR Beacon | Ahri (`kitsune`) | Spirit Orb `attack` audit / amber pulse during model swap |
| `await_approval`, `blocked` | Dispatch Torii | Ahri + Ink Mai | Converge + `greeting` wave + Mandatory HITL Merge Gate banner |
| `merged` | Kintsugi Bridge | Ink Mai (`inkSpirit`) | Celebratory `greeting` bridge crossing as `sync_repo.sh push` commits to Cold Drive |

## 4. `factory/web/app.py` HTTP & SSE Endpoints (Port `8765`)

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Serves Kintsugi Agent Valley UI (`factory/web/valley.html`) |
| `GET` | `/api/config` | Returns `{ repos, models }` from Cold Drive registries |
| `GET` | `/api/agent-os?repo=<repo>` | Returns profiles, `product/*.md`, `index.yml`, standards, and specs |
| `GET` | `/api/proposals` | Lists pending `evolve.py` proposals |
| `GET` | `/api/status` | Returns LLM health, queue depth, active task/model swap, and watchdog countdown |
| `GET` | `/api/events` | Returns last 150 events from `events.jsonl` |
| `GET` | `/api/stream` | `text/event-stream` SSE tailing `events.jsonl` in real time |
| `POST` | `/api/watchdog/ping` | Resets 15-minute idle watchdog timer |
| `POST` | `/api/tasks` | Enqueues a new `foreman.py` task |
| `POST` | `/api/hitl` | Submits `{ task_id, decision: "approve" \| "reject" }` |
| `POST` | `/api/model/switch` | Hot-swaps the `:11434` model via `serve_model.sh` |
| `POST` | `/api/agent-os/apply-profile` | Copies global Agent OS profile standards into the target repo |
| `POST` | `/api/agent-os/discover` | Scans/refreshes Agent OS context for the repo |
| `POST` | `/api/agent-os/shape` | Creates a new dated spec (`shape.md` + `plan.md`) |
| `POST` | `/api/agent-os/save` | Saves edited `standards`, `product`, or `spec` files |
| `POST` | `/api/evolve` | Runs `evolve.py` failure reflection to generate a proposal |
| `POST` | `/api/evolve/apply` | Appends an approved proposal to `AGENTS_LEARNED.md` |
