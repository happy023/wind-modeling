# 从旧版（独立脚本 / modeling_server）迁移

旧仓库用 `src/remote_modeling_*.py` + `modeling_server.py`。
当前版本把引擎收进 `wind_modeling` 包，Web 走 `wind-modeling-server`，离线脚本走 `wind-modeling` CLI。

## 命令对照

| 旧用法 | 新用法 |
|---|---|
| `python remote_modeling_prepare.py` | `wind-modeling prepare --server <id>` |
| `python remote_modeling_upload.py` | `wind-modeling upload --server <id>` |
| `python remote_modeling_generator.py` | `wind-modeling generate --server <id>` |
| `python remote_modeling_collector.py` | `wind-modeling collect --server <id>` |
| `python remote_modeling_pipeline.py` | `wind-modeling run --server <id>` |
| `python modeling_server.py` | `wind-modeling-server` |
| 编辑 `remote_modeling_config.py` | `modeling.servers.yaml`（凭据）+ `modeling.cli.yaml`（本地路径） |

## CLI 配置

```bash
cp modeling.cli.example.yaml modeling.cli.yaml   # 本地路径默认；已 gitignore
# 可选：WIND_MODELING_CLI=/path/to/modeling.cli.yaml
```

## CLI 示例

```bash
# 列出建模机（密码打码）
wind-modeling list

# 完整拉模：从 ./model 扫 .java，结果落到 ./dist
wind-modeling run --server lab-wc11 --root ./model --out ./dist

# 只准备远程目录（会先清理再重建包路径目录）
wind-modeling prepare -s lab-wc11 --class com.example.workflow.model.Foo

# 指定 yaml
wind-modeling run --servers D:/cfg/modeling.servers.yaml -s lab-wc11
```

未传 `--class` 时，会从 `--root` 递归扫描 `.java` 并解析包名。

## Web 变化

| 旧 | 新 |
|---|---|
| 同页「下载结果文件」 | 任务详情页「下载结果」按钮；接口 `GET /api/v1/jobs/{id}/download` |
| `/create_task` `/upload` `/ws` `/download` | 已移除，改用 `/api/v1/jobs…` |
| 单机占坑拒第二客户端 | 多机排队调度 |
| 配置写在 `remote_modeling_config.py` | `modeling.servers.yaml` + 启动同步进库 |

## 库 API（给 windchill-cli 等）

仍稳定：

```python
from wind_modeling import ModelingSession, run_pipeline, build_session_from_config

server, session = build_session_from_config(
    "lab-wc11",
    model_classes=["ext.app.Foo"],
    local_root="./model",
    local_base="./dist",
)
print(run_pipeline(session))
```

## 行为差异（有意为之）

1. **prepare 会删除本次类相关远程文件**（`RESULT_TEMPLATES`，含 `src/.../*.java`），并确保包路径目录存在；不做整目录 `rm -rf`，避免误伤同包其它类。流水线结束后（成功/失败/取消）还会再清一次。
2. 本地上传/结果默认落在平台 `data/`（Web）；CLI 仍由 `--root` / `--out` 指定。
3. 成功/取消的任务也可在 Web 上「重新执行」。
4. 源码编码自动检测为 `utf-8` / `gbk`（混编拒绝）；ant 必须传 `-Dclass.encoding=UTF-8|GBK`
   （`tools.xml` 的 javac 属性；`-Dencoding` 无效，2026-12-16 已纠正）。
