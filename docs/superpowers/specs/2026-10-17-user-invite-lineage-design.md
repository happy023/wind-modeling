# 用户管理：邀请关系可见

## 目标

管理员用户列表可见每位用户的邀请人、注册所用邀请码、发出的邀请码数、邀请到的用户。

## 数据

schema **v7**，`users` 新增：

| 字段 | 说明 |
|------|------|
| `invited_by_user_id` | 可空；注册时取邀请码的 `created_by_user_id` |
| `invite_code` | 可空；注册时所用码 |

bootstrap 管理员两字段为空。历史用户无回填。

## API

`GET /api/v1/users` 每行增加：

- `invited_by`：邀请人 username（无则 null）
- `invite_code`：注册码（无则 null）
- `invites_issued`：该用户创建的邀请码条数
- `invited_users`：被其邀请的 username 列表（最多 8）

## UI

`#/users` 增加列：邀请人、邀请码、邀请用户。
