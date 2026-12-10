# 远程清理 + 源码编码 实现计划

规格：`docs/superpowers/specs/2026-11-02-cleanup-encoding-design.md`

## 任务

- [x] `core/encoding.py`：检测单文件 / 目录；不一致抛错
- [x] `class_parser`：按 encoding 读文件；提交路径先检测再解析
- [x] schema v8：`source_encoding` / `cleanup_warning`；JobRepository / mapping / JobOut
- [x] `steps.cleanup_remote` + `generate` 使用 config encoding
- [x] `ModelingSession.encoding`；SSH/Agent 注入
- [x] `ModelingRunner` finally 清理；`RunResult.cleanup_error`
- [x] scheduler `on_finished` 写 `cleanup_warning`；Agent 协议透传
- [x] 前端详情页 warning 横幅
- [x] 测试：encoding / runner cleanup / generate -Dencoding

## 验收

- 成功或失败后远程类文件被删（命令发出）
- 清理失败任务仍成功/失败原样，详情有清理警告
- GBK 源可提交并 ant 带 `-Dencoding=gbk`；UTF-8/GBK 混传 400
