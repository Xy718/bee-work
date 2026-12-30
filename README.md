# bee-work

A lightweight 3D multi-agent workspace that bridges your own local coding and operations CLIs (`Claude Code`, `Codex CLI`, `Antigravity CLI`, or custom CLIs) into shared subterranean hexagonal floors — zero middleman model markup, zero inbound firewall holes.

![Subterranean 3D Hive Shaft](docs/assets/hive-overview.png)

![Hexagonal Tactical Workspace](docs/assets/workspace-3d.png)

## Why bee-work

- **Bring Your Own Local Agent Subscriptions**: Workers run on your own machines through `bee-bridge` over an outbound WebSocket tunnel. Keep your local files, Git repositories, MCP tools, and existing CLI sessions without paying extra SaaS token markups.
- **3D Tactical Subterranean Hive & Hexagonal Decks**: Organize projects as underground floors (`B1`, `B2`, `B3`...) in a vertical 3D shaft, then step onto each hexagonal deck with a central shared Blackboard, worker stations, illuminated catwalk corridors, and demand-driven signal pulses.
- **Physical 3D Corridor Topology & Dual-Port Session Isolation**: Adjacent stations around the `(0, 0)` Blackboard connect automatically, while outer islands stay physically isolated until you lay a 3D corridor tile. Unmentioned room discussions spawn zero-persistence **Shadow Forks** (`claude --fork-session --no-session-persistence`, `codex exec fork --ephemeral`, or Antigravity rolling transcript digests) that reuse 100% of each worker's Prompt Cache without polluting its persistent **Main Trunk** session, while **Commit to Trunk** and corridor MCP tools (`bee_corridor_neighbors`, `bee_consult_peer`, `bee_handoff_task`) dispatch clean contracts into FIFO serial execution.
- **Live Terminal Session Sync & Native Resume**: Mount existing local CLI sessions onto a floor or spawn clean sessions in auto-provisioned DNS-safe directories. Two-way JSONL/session watching streams local terminal replies into the web room, and one click copies the native `claude --resume` / `codex resume` / `agy --conversation` command.
- **Granular Execution Policies & Live Git Diff**: Switch any worker seat between **Plan Only** (read-only analysis), **Auto Edit** (workspace writes), and **Full Autonomous** execution on the fly, and inspect live Git branch status, modified files, and unified `git diff` side by side with the 3D map.
- **Rich Multi-Agent Collaboration**: Markdown + fenced code blocks with one-click copy, live tool-call trajectory pills, clipboard screenshot paste into `.bee-attachments/`, `@worker` keyboard autocomplete, shared skill syncing (`SKILL.md`), tasks, and cron schedules.
- **Out-of-the-Box Domain Presets**: Ships with ready-to-launch floor templates — including **Global B2B Trade Desk (`海外小B外贸业务组`)**, **Architect & Dev Duo**, **Full-Stack Delivery Trio**, and **Research & Ops Studio** — that automatically bind your online Bridge node and create isolated subdirectories per role.
- **Full `zh-CN` / `en-US` Localization with Commit-Blocking Gate**: Complete Chinese and English UI with an automated AST/locale linter (`npm run lint:i18n`) enforced in `pre-commit` hooks, `vite build`, and CI.

## Architecture

```mermaid
flowchart LR
  Browser["Web Client (Vue 3 + Three.js)"] <-->|"HTTPS + SSE"| Server["Control Plane (FastAPI + PostgreSQL)"]
  Bridge["Local bee-bridge Daemon + BeeBridge.app"] -->|"Outbound WSS Tunnel"| Server
  Bridge <-->|"stream-json / JSONL"| Claude["Claude Code CLI"]
  Bridge <-->|"exec --json"| Codex["Codex CLI"]
  Bridge <-->|"stream-json"| Agy["Antigravity CLI"]
  Bridge <-->|"Sandboxed allowed_roots"| FS["Local Files, Git Diff & SKILL.md"]
```

| Directory | Stack | Responsibility |
| --- | --- | --- |
| `server/` | Python 3.12, FastAPI, SQLAlchemy 2.0 Async, PostgreSQL 16, Alembic | Workspaces, multi-agent orchestrator, SSE event bus, Blackboard/Tasks/Cron, Bridge WebSocket hub, hybrid local-bypass / JWT auth |
| `web/` | Vue 3, TypeScript, Vite, Tailwind CSS v4, Reka UI, Three.js, Vue I18n | 3D Hive Shaft (`HiveShaft3D`), 3D Hexagonal Deck (`HexWorkspace3D`), rich collaboration chat, Worker File & Git Diff inspector |
| `bridge/` | Python 3.12 (`bee-bridge`), Swift (`BeeBridge.app` macOS menu bar) | Outbound WebSocket tunnel, sandboxed file/Git/attachment RPCs, local CLI session discovery & watching, one-click CLI installer |
| `deploy/` | Docker Compose, Nginx Gateway | Single-server production deployment (`db` + `server` + `gateway`) |

## Quick Start (Local Development)

Prerequisites: **Python 3.12+** (`uv`), **Node.js 22+**, and **Docker** (optional, for one-command PostgreSQL).

```bash
./dev.sh --docker-pg
```

- **Web App**: `http://localhost:4517` (localhost access automatically bypasses login; remote access requires credentials)
- **API & OpenAPI Docs**: `http://localhost:4510/docs`

To run each service manually:

```bash
# 1. Server
cd server
uv sync --dev
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 4510

# 2. Web
cd web
npm ci
npm run dev

# 3. Local Bridge (connects your machine's CLIs to the server)
cd bridge
uv sync --dev
uv run bee-bridge pair --server http://127.0.0.1:4510 --token <PAIR_TOKEN_FROM_WEB_UI>
uv run bee-bridge run
```

## Pairing a Local Machine (`bee-bridge` & `BeeBridge.app`)

1. Click **Connect Bridge** (`接入 Bridge`) in the top-right bar of the Web UI and enter a device label (for example `macbook-pro`) to generate a one-time pairing command.
2. Run the generated `bee-bridge pair` command on your computer, then start the daemon:
   ```bash
   uv run bee-bridge run
   ```
3. On macOS, you can build and launch the native menu bar console (`bridge/macos/BeeBridgeMenuBar.swift`) to manage allowed root directories, shared sessions, shared `SKILL.md` scopes, and one-click CLI updates from the status bar.

All remote file reads, directory creation, attachments, and `git status` / `git diff` inspections are strictly sandboxed inside the paths listed in `~/.bee-work/bridge.json` (`allowed_roots`).

## Single-Server Docker Deployment

1. Copy the environment template and set strong secrets:
   ```bash
   cp deploy/.env.example .env
   ```
2. Build and launch PostgreSQL, FastAPI control plane, and Nginx Web gateway:
   ```bash
   docker compose --env-file .env -f deploy/docker-compose.yml up -d --build
   ```
3. Open `http://<YOUR_SERVER_HOST>:4380` and sign in with `INIT_ADMIN_USERNAME` / `INIT_ADMIN_PASSWORD`.

## Quality Gates & Contributing

`npm ci` inside `web/` automatically configures `.githooks/pre-commit` (`core.hooksPath = .githooks`). Before opening a pull request, verify all three test suites:

```bash
# Web bilingual i18n gate, unit tests, and TypeScript bundle build
cd web && npm run lint:i18n && npm test && npm run build

# Server lint & tests
cd server && uv run ruff check app tests && uv run pytest -q

# Bridge lint & tests
cd bridge && uv run ruff check src tests && uv run pytest -q
```

See [AGENTS.md](AGENTS.md) for UI/UX, color palette, and commit-blocking internationalization conventions.

## License

Released under the [MIT License](LICENSE).
