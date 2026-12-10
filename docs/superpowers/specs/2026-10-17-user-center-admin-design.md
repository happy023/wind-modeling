# 用户中心 + 管理员用户管理

日期：2026-10-17  
状态：已定稿  

## 问题

鉴权与邀请已落地，但：

- `#/account` 只有邀请，用户无法改自己的资料/密码，也无语言/主题等偏好入口
- 管理员无法列出用户、禁用登录、改角色、重置密码或编辑他人资料
- `users.disabled` 已在登录与 session 解析中生效，但没有任何写入 API

## 目标

1. **用户中心**：登录用户查看/编辑自己的显示名与邮箱，修改密码；本机设置语言与主题
2. **用户管理**：管理员列表、禁用/启用登录、改角色、重置密码、编辑他人显示名/邮箱
3. 安全护栏：不能禁用自己；不能禁用或降级最后一个未禁用的 admin；禁用/重置密码后踢掉该用户全部 session

## 非目标

- 真删用户（硬删）及任务归属迁移
- 邮箱验证 / 改用户名
- 语言/主题入库（换设备同步）
- SSO、密码复杂度策略、Bearer Token

## 讨论记录与结论

### 澄清问答（一次批次前的逐步问答 + 最终批次）

| # | 问题 | 选项摘要 | 结论 |
|---|---|---|---|
| 1 | 用户中心第一版范围 | A 最简 / B +改用户名 / C 扩展字段+偏好 | **C** |
| 2 | C 具体项 | 1 显示名 2 邮箱 3 语言 4 主题 5 工作台偏好… | **1,2,3,4** |
| 3 | 删用户时任务处置 | A 置空归属 / B 连带删任务 / C 不做真删只禁用 / D orphan | **C** |
| 4 | 管理员能力 | A 列表 B 禁/启 C 改角色 D 重置密码 E 编资料 | **A–E 全要** |
| 5 | 「删除」入口 | A 无删除只有禁用 / B 删除=永久禁用 | **A** |
| 6 | 邮箱规则 | A 可选不唯一 / B 可选有值则唯一 / C 必填唯一 | **B** |
| 7 | 语言主题存储 | A DB / B 仅 localStorage / C 登录 DB+游客本地 | **B** |
| 8 | 页面入口 | A 扩 account / B account=中心邀请另页 / C settings + account 邀请 + users | **C** |
| 9 | 护栏 | 不禁自己 / 最后 admin / 禁用踢 session | **全开** |
| 10 | 本轮不做 | 邮箱验证、改用户名、真删、任务归属 | **确认不做** |

补充约定（用户）：澄清问题一次问完；讨论与方案写入文档；定稿后不要反复确认。

### 方案对比

| | A. 贴合现有（采用） | B. 独立 Admin 模块 | C. 偏好也入库 |
|---|---|---|---|
| 思路 | 扩 `UserRow` + auth/users 路由；偏好 localStorage；hash SPA | 另建 admin 包 | 语言主题进 DB |
| 优点 | 改动小，复用 `require_*` 与 monitor 门禁 | 边界清晰 | 跨设备同步 |
| 缺点 | admin API 在 users 路由 | 对本项目过重 | 与已选「本机偏好」冲突 |

**采用 A。**

## 数据模型

`users` 新增：

| 字段 | 类型 | 说明 |
|---|---|---|
| `display_name` | `String(64)`，可空，默认 `""` | 显示名 |
| `email` | `String(255)`，可空 | 有值则**全局唯一**（DB unique + 服务层） |

不改：`username`、`role`、`disabled`、`password_hash`、`created_at`。

迁移：schema **v5**，`ALTER` 加列；email 唯一索引（允许多个 NULL/空串策略：空串统一存 `NULL`，避免唯一冲突）。

偏好（不进库）：

- `localStorage` 键：`wm.locale`（`zh` \| `en`）、`wm.theme`（`light` \| `dark` \| `system`）

## API

### 用户中心（`require_user`，除 me 的 guest 分支）

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/auth/me` | 登录时额外返回 `display_name`、`email`、`created_at`；guest 仍为身份四元组 |
| `PATCH` | `/api/v1/auth/me` | body：`display_name?`、`email?`；空串清邮箱为 NULL；不可改 username/role/disabled |
| `POST` | `/api/v1/auth/change-password` | `old_password`、`new_password`；校验旧密；更新 hash；**删除该用户全部 session 后为当前请求重新签发 session**（其它设备踢下线，本机保持登录） |

### 管理员（`require_admin`）

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/users` | 列表字段：id、username、display_name、email、role、disabled、created_at |
| `PATCH` | `/api/v1/users/{id}` | 可改：`disabled`、`role`、`display_name`、`email` |
| `POST` | `/api/v1/users/{id}/reset-password` | `new_password`；成功后删除该用户全部 session |

**无 DELETE 用户接口。**

### 护栏与错误

- 不能对**自己**设置 `disabled` 或改 `role`（改自己资料走 `/auth/me`）
- 不能禁用或降级「最后一个未禁用的 admin」（含把自己从唯一 admin 降为 user）
- `disabled=true` 或重置他人密码：立即 `DELETE` 该用户所有 sessions
- 建议错误码：`email_taken`、`last_admin`、`cannot_modify_self`、`invalid_credentials`（改密旧密错误）、`forbidden` / `unauthorized`（沿用现有）

## 前端

| Hash | 页面 | 门禁 |
|---|---|---|
| `#/settings` | 用户中心：资料、改密、语言、主题 | 需登录，否则跳转登录 |
| `#/account` | 邀请（现有） | 需登录 |
| `#/users` | 用户管理表：禁/启、改角色、重置密码、编显示名/邮箱 | 仅 admin（同 monitor） |

导航：

- 登录后侧栏显示「设置」→ `#/settings`
- admin 侧栏显示「用户」→ `#/users`
- 顶栏用户名可链到 `#/settings`
- 邀请入口保持「邀请」→ `#/account`

主题：读 `wm.theme`，设置 `document.documentElement` 的 `data-theme`（或等价）；`system` 跟 `prefers-color-scheme`。  
语言：读 `wm.locale`，对用户中心/用户管理及相关 chrome 文案做最小 i18n（至少覆盖新页与顶栏关键文案；全站完整 i18n 不要求一次做完，但开关与存储必须就绪，缺文案时回退中文）。

## 测试要点

- PATCH me：更新显示名/邮箱；邮箱冲突；空串清邮箱
- 改密：旧密错误失败；成功后其它 session 失效、当前仍可用
- GET/PATCH users：非 admin 403
- 禁用用户：立即无法用旧 session；登录拒绝
- 启用恢复登录
- 不能禁自己；不能动最后一个 admin
- 重置密码踢 session
- 前端路由门禁（可测 API 为主，UI 烟雾手动）

## 实现落点（文件）

- `db/models.py`、`db/migrations.py`（v5）
- `db/repositories/users.py`（list/update/email/set_disabled/password + session delete_for_user）
- `services/auth_service.py`
- `api_app/routes/auth.py`、新建 `api_app/routes/users.py`
- `static/js/pages/settings.js`、`users.js`；`main.js` / `index.html` / `api.js`；主题/语言小模块
- `tests/test_auth.py` 或 `tests/test_users.py`
