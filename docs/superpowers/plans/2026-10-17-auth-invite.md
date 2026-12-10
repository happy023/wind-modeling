# Auth / Invite / Job Isolation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cookie Session 鉴权、邀请码注册、任务按 `owner_user_id` 隔离、登录优先排队、admin 监控删任务。

**Architecture:** DB 表 `users` / `invite_codes` / `sessions`；`jobs.owner_user_id`；FastAPI 依赖解析当前身份；服务端强制 priority；前端顶栏登录/邀请 + 按角色藏导航与写操作。

**Tech Stack:** 现有 FastAPI + SQLAlchemy + 静态 JS；密码用 `hashlib.pbkdf2_hmac`；Session Cookie HttpOnly。

## Global Constraints

- 游客 `owner_user_id IS NULL` 共享池；user 仅自己；admin 全部
- 登录 `priority=10`，游客 `0`；忽略客户端 priority
- 邀请注册固定 `user`；bootstrap `WIND_MODELING_BOOTSTRAP_ADMIN`
- Agent WS / 调度不走用户 Session
- 不引入新重型依赖；不上传 Alembic

## File map

| Path | Role |
|---|---|
| `db/models.py` | UserRow, InviteCodeRow, SessionRow；JobRow.owner_user_id |
| `db/migrations.py` | v4 create auth tables + owner column |
| `services/auth_service.py` | hash/verify、login、register、invite、bootstrap、session |
| `db/repositories/users.py` | users / invites / sessions CRUD |
| `api_app/deps.py` | `get_actor` / `require_user` / `require_admin` |
| `api_app/routes/auth.py` | me/login/logout/register/invite-codes |
| `api_app/routes/jobs.py` + `job_service.py` | 过滤、强制 owner/priority、delete |
| `api_app/routes/workers.py` + `agent.py` | 写操作 / 配对码 require_admin |
| `api_app/routes/system.py` | stats/monitor require_admin（或保持公开只读非敏感；监控删任务 admin） |
| `settings.py` | `bootstrap_admin`, `session_ttl_hours`, `session_cookie_secure` |
| `static/js/*` | auth 状态、登录/注册页、导航、workers/monitor UI |
| `tests/test_auth.py` | 核心契约 |

---

### Task 1: Schema + password/session primitives

**Files:** models, migrations, repositories/users.py, auth_service.py (hash + session), settings bootstrap field, `__init__` exports

- [x] Add ORM + migration v4
- [x] `hash_password` / `verify_password` / create session cookie value
- [x] Test: create user, verify password, migrate upgrades
- [x] Commit (batched)

### Task 2: Auth API + bootstrap

**Files:** routes/auth.py, deps.py, app.py include router, context lifespan bootstrap

- [x] Endpoints: me, login, logout, register, invite CRUD
- [x] Bootstrap on startup from `WIND_MODELING_BOOTSTRAP_ADMIN`
- [x] Test: bootstrap admin, invite→register, no-code reject, session cookie
- [x] Commit (batched)

### Task 3: Job isolation + priority + delete

**Files:** JobRequest/JobRow/repo/service/routes/jobs, retention reuse for delete, mapping

- [x] create forces owner+priority; list/detail/logs/download/cancel/retry filter
- [x] `DELETE /api/v1/jobs/{id}` admin, terminal only
- [x] Test: guest vs user visibility, 403, priority 10/0, delete
- [x] Commit (batched)

### Task 4: Workers/agent/monitor gates

**Files:** workers.py, agent.py pairing, system stats if needed

- [x] Write endpoints + pairing require admin
- [x] Test 403 for guest/user on pairing create
- [x] Commit (batched)

### Task 5: Frontend

**Files:** index.html, main.js, api.js, new login/register/account pages, workers.js, monitor.js

- [x] Topbar auth; hide monitor for non-admin; pairing UI admin-only
- [x] Invite link UI for logged-in users; delete on monitor
- [x] Commit (batched)

### Task 6: Docs touch-up

**Files:** DEPLOY.md §7, PLAN.md 6.1 note, README 一句

- [x] Document bootstrap env + guest/user/admin
- [x] Commit (batched)
