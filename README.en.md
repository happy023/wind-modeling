# Windchill Online Modeling Platform

**Language:** [中文](README.md) | **English**

Turn “pull a Windchill model” into an online service with **version choice, multi-user concurrency, ordered queues, and visible progress**.

- **Recommended: Offline modeling worker (`kind: local`)**: Hub runs a local offline toolkit (no VM / SSH / Agent). Upload `.java` → produce class / ClassInfo / SQL, with full progress and results on the job detail page
- **Versioned workers**: Submitting a job **requires picking a modeling machine** (and its Windchill version). The scheduler dispatches only to that node; if it is busy or offline, the job waits — it is never reassigned to another machine
- **Queue instead of reject**: Windchill itself does not support concurrent modeling; jobs on the same machine queue automatically. A second online machine can run in parallel
- **Two more worker types** (when you need a full Windchill environment):
  - **Hub SSH**: Platform SSHs into the machine; credentials live in `modeling.servers.yaml`
  - **Self-hosted Agent**: A script on the modeling machine opens a reverse WebSocket to the Hub — good for NAT / private networks, **credentials never leave the machine**
- **Visible progress**: Live logs, reconnect catch-up, four-step pipeline, online result preview and ZIP download
- **Persistence**: Jobs, logs, workers, and audit timeline are stored (SQLite by default; switch to PostgreSQL / MySQL without pain)
- **Guest / login / admin**: Guests share a task pool; logged-in users see only their jobs and get queue priority; admins see everything, can monitor/delete jobs, and issue Agent pairing codes (`WIND_MODELING_BOOTSTRAP_ADMIN` seeds the first admin; invite-link registration)

```
Browser ──HTTP/WS──▶  Hub (this platform)  ──local call──▶  Offline toolkit (recommended, kind=local)
                           │  │
                           │  ├──SSH──────▶  Worker A (full WC, optional)
                           │  └──WS push──▶  Worker B (user Agent, optional)
                           ▼
                       data/ (SQLite + uploads + results)
```

---

## Recommended: Offline modeling worker

No full Windchill VM required: place the offline toolkit on the Hub host (Windows or Linux), register `kind: local` in `modeling.servers.yaml`, and the platform invokes the toolkit directly.

| | Offline worker (recommended) | SSH / Agent |
|---|---|---|
| Dependencies | Local toolkit directory | Full Windchill + network |
| Credentials | No SSH / no Agent keys | SSH password or Agent pairing |
| Best for | Day-to-day modeling, shared cloud toolkits | When you must model against a real WC env |

Job detail example (finished run on “Cloud WC11 Offline Modeling Machine” — logs, artifacts, download):

![Offline modeling job detail: four-step pipeline, generated results, and live logs](docs/images/offline-modeling-task.png)

**Config example** (copy `modeling.servers.example.yaml`, uncomment, and fix the path):

```yaml
default: local-wc11

servers:
  local-wc11:
    kind: local
    label: "Cloud WC11 Offline Modeling Machine"   # shown on workbench / job detail
    toolkit_root: D:/vm/windchill-model-toolkit-11   # Linux e.g. /opt/wc11-offline
    wc_versions: ["11.0"]
    concurrency: 1
    enabled: true
```

Notes:

- `toolkit_root` is required; no `host` / `user` / `password`
- Health probe checks the toolkit entrypoint, `windchill/bin/tools.xml`, and the bundled JDK
- One job per machine; the same `toolkit_root` also uses a file lock to avoid directory conflicts from duplicate config
- Multiple versions = multiple toolkit dirs → multiple yaml entries → multiple offline workers
- On the workbench, **pick that machine**; if it is busy/offline, wait — no reassignment to another node

---

## Up and running in 30 seconds

```bash
# 1. Install (Python 3.10+)
pip install -e ".[server]"

# 2. Register workers (copy the example; start with kind: local offline toolkit)
cp modeling.servers.example.yaml modeling.servers.yaml

# 3. Start
wind-modeling-server                      # default 0.0.0.0:8080
```

Open <http://localhost:8080>. API docs at `/docs`.

---

## Workflow

1. **Workbench**: Pick a modeling machine (and version) → drop `.java` model sources → submit
2. **Queue**: If the chosen machine is busy or offline, the job waits in queue; the page shows position and ETA
3. **Run**: Scheduler takes the head of the queue by “priority → enqueue time” and dispatches **only to the user-selected node**
4. **Logs**: Job detail streams the four-step pipeline (prepare → upload → generate → collect),
   with level/keyword filters and automatic catch-up after reconnect
5. **Download**: Preview the file list online or download a ZIP when done

> Tip: Model sources must be `.java` files with both a `package` and a `class` declaration;
> invalid uploads are rejected with a reason (otherwise ant produces junk).

---

## Worker config (SSH, optional)

A full Windchill environment can still be reached over SSH. `modeling.servers.yaml` is the **single source of truth** for the worker list; the platform syncs it into the database on startup:

```yaml
default: lab-wc11

servers:
  lab-wc11:
    label: "Lab WC11 Modeling Machine"
    host: 192.168.1.100
    user: root
    password: "change-me"        # plaintext: local file only; Hub does not phone home
    port: 22
    wt_home: /ptc/Windchill_11.0/Windchill
    os: linux                    # optional: linux / windows; omit to detect after connect
    timeout: 60
    wc_versions: ["11.0"]        # omit to infer from wt_home
    concurrency: 1               # Windchill has no concurrency; keep 1
    enabled: true
```

- Restart after editing the yaml (`wind-modeling-server --sync-only` syncs without serving)
- Machines removed from yaml are disabled automatically (historical job links kept)
- You can also temporarily disable / change version capabilities on the Workers page without editing the file
- For offline toolkit (`kind: local`), see **Recommended: Offline modeling worker** above

---

## Self-hosted Agent (optional)

Use when the modeling machine sits behind NAT / a private network, or you do not want to hand SSH passwords to the Hub. Prefer the offline worker for day-to-day modeling.

**Onboarding**

1. Hub admin: `python scripts/prepare_agent_bins.py` (`data/agent/`: Windows exe + source zip).
2. User: Workers page → create pairing code → **Connect Agent** → fill the form:
   - **Download Agent** (Windows): `wm-agent-windows.zip`, unzip and run `start.bat`
   - **Build from source** (Linux / Mac): `wm-agent-src.zip`, follow `BUILD.md` inside

Notes:

- Agent **connects outbound** to the Hub; the modeling machine needs no open ports or public IP
- SSH credentials and `WT_HOME` stay in local `config.json`
- After pairing, the Hub issues a long-lived key to disk; later reconnects do not need a new code
- Every dispatched job is HMAC-signed; the Agent verifies before running
- See [`docs/AGENT.md`](docs/AGENT.md)
- Hub heartbeat timeout (default 30s) marks the worker offline; lost jobs are re-queued per policy
- Protocol details: [`docs/AGENT.md`](docs/AGENT.md)

---

## CLI

```bash
wind-modeling-server                      # start platform
wind-modeling-server --port 9000          # custom port
wind-modeling-server --init-db            # create/upgrade schema only
wind-modeling-server --sync-only          # sync worker list only
wind-modeling-server --database-url postgresql+psycopg://user:pw@host/db   # switch DB
wind-modeling-server --reload             # dev mode

# Offline modeling CLI (talks to yaml servers; unrelated to platform jobs)
cp modeling.cli.example.yaml modeling.cli.yaml   # optional local defaults
wind-modeling list
wind-modeling run --server lab-wc11 --root ./model --out ./dist
wind-modeling prepare|upload|generate|collect -s lab-wc11
```

Migrating from older scripts: [`docs/MIGRATION.md`](docs/MIGRATION.md).

## Configuration

All settings accept env vars (prefix `WIND_MODELING_`) or `.env`:

| Variable | Default | Description |
|---|---|---|
| `WIND_MODELING_DATA_DIR` | `<repo>/data` | Data root (DB / uploads / results / logs) |
| `WIND_MODELING_DATABASE_URL` | `sqlite+pysqlite:///data/wind_modeling.db` | Change this to switch DB |
| `WIND_MODELING_SERVERS` | auto-discover | Path to `modeling.servers.yaml` |
| `WIND_MODELING_HOST` / `_PORT` | `0.0.0.0` / `8080` | Listen address |
| `WIND_MODELING_SCHEDULER_TICK_SECONDS` | `1.0` | Scheduler tick |
| `WIND_MODELING_HEARTBEAT_TIMEOUT_SECONDS` | `30` | Agent heartbeat timeout (offline) |
| `WIND_MODELING_JOB_TIMEOUT_SECONDS` | `7200` | Max job runtime |
| `WIND_MODELING_JOB_MAX_ATTEMPTS` | `0` | Max requeues on disconnect etc.; **0 = unlimited** |
| `WIND_MODELING_MAX_UPLOAD_FILES` / `_BYTES` | `50` / `32MB` | Upload limits |
| `WIND_MODELING_RESULT_RETENTION_DAYS` | `7` | Artifact retention days (0 = never clean) |
| `WIND_MODELING_ROOT_PATH` | empty | Reverse-proxy subpath, e.g. `/modeling` |

---

## API at a glance

| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/system/info` · `/stats` · `/health` | Platform info / live metrics / health |
| GET | `/api/v1/workers` · `/versions` | Worker list / available versions |
| POST | `/api/v1/workers/{id}/enabled` · `/capabilities` | Enable/disable / version capabilities |
| POST/GET/DELETE | `/api/v1/workers/pairing-codes[/{code}]` | Agent pairing codes |
| WS | `/api/v1/agent/ws` | Agent channel (Agent connects) |
| GET/POST | `/api/v1/jobs` | Job list / submit upload |
| GET | `/api/v1/jobs/{id}` · `/logs` · `/queue` · `/results` | Detail / logs (delta) / queue / results |
| POST | `/api/v1/jobs/{id}/cancel` · `/retry` | Cancel / retry |
| GET | `/api/v1/jobs/{id}/download` | Result ZIP |
| WS | `/api/v1/ws?job_id=&since_seq=` | Browser live logs |

---

## Library usage (unchanged)

External tools such as `windchill-cli` keep calling the same API:

```python
from wind_modeling import ModelingSession, run_pipeline, build_session_from_config

server, session = build_session_from_config(
    "lab-wc11",                       # machine id in modeling.servers.yaml
    model_classes=["ext.app.process.model.BOPTableConfig"],
    local_root="./model", local_base="./dist",
)
print(run_pipeline(session))
```

Engine lives in `wind_modeling.engine` (`steps` four-step pipeline / `pipeline` one-shot / `executor` SSH session / `platform` OS differences).

---

## Development

```bash
pip install -e ".[server,dev]"
pytest -q                 # domain / persistence / scheduler / execution / API / Agent / retention
pytest tests/test_scheduler.py -q
```

## Docs

| Doc | Contents |
|---|---|
| [DESIGN.md](docs/DESIGN.md) | **Design**: requirements, architecture, Agent options, security, DB layer, ADRs, known limits *(Chinese)* |
| [PLAN.md](docs/PLAN.md) | **Plan**: P0–P5 milestones, acceptance, tests, smoke notes, fixed defects *(Chinese)* |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Engineering rules: dependency direction, DB portability, log path, state machine *(Chinese)* |
| [DEPLOY.md](docs/DEPLOY.md) | Ops: systemd, reverse proxy, DB switch, backup, capacity, troubleshooting *(Chinese)* |

## Layout

```
src/wind_modeling/
  engine/        Windchill engine: config/platform/logs/executor/
                 steps (four-step pipeline) / pipeline
  core/          Domain model (pure data + rules, no I/O)
  settings.py    Platform settings (env overrides)
  servers.py     Worker inventory (modeling.servers.yaml)
  api.py         Library façade (ModelingSession + steps + run_pipeline)
  db/            SQLAlchemy models, sessions, migrations, repos
  execution/     Orchestration: runner / ssh_backend / local_backend / protocol / logbus
  scheduler/     Queue / dispatch / patrol / lost-job transfer (sole writer of job state)
  services/      Jobs / workers / pairing codes / class parse / upload / retention
  worker_agent/  Agent: gateway (Hub) / runtime / cli (Agent side)
  api_app/       FastAPI routes (thin)
  static/        Frontend (no-build ES modules, shipped in the package)
tests/           Unit + integration (pytest)
docs/            Design / plan / architecture / deploy / images
data/            DB, uploads, results, logs (created automatically)
```

## License

MIT
