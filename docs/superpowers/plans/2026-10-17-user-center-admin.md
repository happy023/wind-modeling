# 用户中心 + 管理员用户管理 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用户可在 `#/settings` 管理资料/改密/本机语言主题；管理员在 `#/users` 列表并禁/启登录、改角色、重置密码、编辑他人显示名与邮箱。

**Architecture:** schema v5 为 `users` 增加 `display_name`/`email`；扩展 `auth` 与新建 `users` 管理路由；偏好仅 `localStorage`；前端门禁对齐 `#/monitor`。

**Tech Stack:** 现有 FastAPI + SQLAlchemy + 静态 JS；无新重型依赖。

**Spec:** `docs/superpowers/specs/2026-10-17-user-center-admin-design.md`

## Global Constraints

- 无硬删用户；无邮箱验证；不改 username；偏好不入库
- 邮箱：可选；有值则唯一；空串存 `NULL`
- 不能禁/改自己的 `disabled`/`role`；不能动最后一个未禁用 admin
- 禁用或重置他人密码 → 删该用户全部 sessions
- 改密：踢全部 session 后为当前请求重新签发

## File map

| Path | Role |
|---|---|
| `db/models.py` | `UserRow.display_name` / `email` |
| `db/migrations.py` | v5 ALTER + email unique |
| `db/repositories/users.py` | list/update/get_by_email；`SessionRepository.delete_for_user` |
| `services/auth_service.py` | update_me、change_password、admin patch/list/reset、护栏 |
| `api_app/routes/auth.py` | PATCH me、change-password；扩展 me 响应 |
| `api_app/routes/users.py` | GET/PATCH users、reset-password |
| `api_app/app.py` | include users router |
| `static/js/pages/settings.js` | 用户中心页 |
| `static/js/pages/users.js` | 管理页 |
| `static/js/prefs.js`（或等价） | locale/theme 读写与 apply |
| `static/js/api.js` / `main.js` / `index.html` | API、路由、导航 |
| `tests/test_users.py` | API 契约与护栏 |

---

### Task 1: Schema v5 + repository

**Files:** `models.py`, `migrations.py`, `repositories/users.py`

- [x] `UserRow` 增加 `display_name`（默认 `""`）、`email`（nullable，unique）
- [x] `_CURRENT_SCHEMA_VERSION = 5`；`_v5_user_profile`：加列 + unique index on email
- [x] `UserRepository.list_all` / `get_by_email` / `update_profile` 字段写入
- [x] `SessionRepository.delete_for_user(session, user_id)`
- [x] 测试迁移升级与 email 唯一（可放 Task 3 一并测）

### Task 2: AuthService + API

**Files:** `auth_service.py`, `routes/auth.py`, `routes/users.py`, `app.py`

- [x] `update_me(actor, display_name=, email=)`；规范化 email（空→NULL）；冲突 → `email_taken`
- [x] `change_password(actor, old, new)`；失败 `invalid_credentials`；成功删 sessions + 返回新 session id
- [x] `list_users` / `admin_update_user` / `reset_password` + 护栏 `cannot_modify_self` / `last_admin`
- [x] 路由挂载；`GET /auth/me` 登录态带新字段
- [x] Cookie：change-password 响应 Set-Cookie 新 session

### Task 3: Tests

**Files:** `tests/test_users.py`（或扩 `test_auth.py`）

- [x] me patch、email 唯一、改密踢其它 session
- [x] admin list/patch/reset；非 admin 403
- [x] 禁自己 / 最后 admin 失败；禁用后旧 cookie 变 guest

### Task 4: Frontend

**Files:** `settings.js`, `users.js`, `prefs.js`, `api.js`, `main.js`, `index.html`，必要 CSS

- [x] `#/settings`：资料表单、改密、语言/主题控件；登录门禁
- [x] `#/users`：表格 + 禁/启、角色、重置密码、编辑资料；admin 门禁
- [x] 侧栏「设置」「用户」；顶栏链到 settings
- [x] `prefs.js`：`wm.locale` / `wm.theme`；启动 apply；最小中英切换（新页 + 关键 chrome）

### Task 5: Docs touch（可选）

- [x] 跳过（ARCHITECTURE 无账户专章需改）
