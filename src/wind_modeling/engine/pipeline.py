"""一次性跑完建模流水线：准备目录 → 上传模型 → 生成代码 → 收集结果。

平台不用本模块（见 ``execution.runner``）；库门面 ``session.run_pipeline`` 走这里。
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from .logs import log
from .steps import (
    cleanup_remote,
    collect_files,
    generate_code,
    prepare_directories,
    upload_models,
)

__all__ = ["modeling", "run_pipeline", "STAGES"]

STAGES: Tuple[Tuple[str, str, object], ...] = (
    ("准备目录", "prepare", prepare_directories),
    ("上传模型", "upload", upload_models),
    ("生成代码", "generate", generate_code),
    ("收集结果", "collect", collect_files),
)


def modeling(
    model_classes: Optional[List[str]] = None,
    ssh_config: Optional[dict] = None,
    modeling_config: Optional[dict] = None,
) -> Tuple[bool, Optional[str]]:
    """执行完整建模流程，任一步失败立即停止；结束后始终尝试远程清理。"""
    kwargs = {
        "model_classes": model_classes,
        "ssh_config": ssh_config,
        "modeling_config": modeling_config,
    }
    ok = False
    err: Optional[str] = None
    try:
        log("开始 Windchill 远程建模流程...")
        for title, _step, function in STAGES:
            success, error = function(**kwargs)
            if not success:
                log(f"{title}失败: {error}", "error")
                ok, err = False, error
                break
            log(f"{title}完成", "success")
        else:
            log("所有操作已完成", "success")
            ok, err = True, None
    except Exception as e:
        log(f"建模流程异常: {e}", "error")
        ok, err = False, str(e)
    finally:
        try:
            cleaned, clean_err = cleanup_remote(**kwargs)
            if not cleaned:
                log(f"远程清理失败: {clean_err}", "warning")
            else:
                log("远程清理完成", "success")
        except Exception as clean_exc:
            log(f"远程清理异常: {clean_exc}", "warning")
        prefixes = (modeling_config or {}).get("cleanup_prefixes") or ()
        if prefixes:
            try:
                from .steps import cleanup_package_dirs

                cleaned, clean_err = cleanup_package_dirs(**kwargs)
                if not cleaned:
                    log(f"包前缀清理失败: {clean_err}", "warning")
                else:
                    log("包前缀清理完成", "success")
            except Exception as clean_exc:
                log(f"包前缀清理异常: {clean_exc}", "warning")
    return ok, err


def run_pipeline(
    model_classes: Optional[List[str]] = None,
    ssh_config: Optional[dict] = None,
    modeling_config: Optional[dict] = None,
) -> Tuple[bool, Optional[str]]:
    """``modeling`` 的语义化别名。"""
    return modeling(model_classes, ssh_config, modeling_config)
