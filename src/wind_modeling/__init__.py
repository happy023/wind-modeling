"""wind-modeling：Windchill 远程建模（库 + 平台）。

库用法::

    from wind_modeling import ModelingSession, run_pipeline

平台 / CLI::

    wind-modeling-server     # Web 平台
    wind-modeling-worker     # 建模机 Agent
    wind-modeling            # 离线拉模 CLI
"""

from .servers import (
    ModelingServer,
    ServersFile,
    build_session_from_config,
    list_modeling_servers,
    load_servers,
    resolve_servers_config_path,
)
from .session import ModelingSession, collect, generate, prepare, run_pipeline, upload

__all__ = [
    "ModelingSession",
    "ModelingServer",
    "ServersFile",
    "prepare",
    "upload",
    "generate",
    "collect",
    "run_pipeline",
    "build_session_from_config",
    "list_modeling_servers",
    "load_servers",
    "resolve_servers_config_path",
]

__version__ = "0.2.0"
