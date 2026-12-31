"""公网安全参数。嵌套键使用 WIND_MODELING_SECURITY__...。"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, model_validator


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    running: PositiveInt = 1
    queued: PositiveInt = 1
    minute: NonNegativeInt = 2
    hour: NonNegativeInt = 10
    day: NonNegativeInt = 20
    files: PositiveInt = 10
    file_kib: PositiveInt = 512
    total_kib: PositiveInt = 2048
    timeout: PositiveInt = 120
    source_hours: NonNegativeInt = 1
    result_hours: NonNegativeInt = 24
    log_hours: NonNegativeInt = 24
    record_hours: PositiveInt = 168


class UserLimits(Limits):
    running: PositiveInt = 2
    queued: PositiveInt = 3
    minute: NonNegativeInt = 5
    hour: NonNegativeInt = 30
    day: NonNegativeInt = 100
    files: PositiveInt = 50
    file_kib: PositiveInt = 2048
    total_kib: PositiveInt = 10240
    timeout: PositiveInt = 300
    source_hours: NonNegativeInt = 24
    result_hours: NonNegativeInt = 168
    log_hours: NonNegativeInt = 168
    record_hours: PositiveInt = 720


class AdminLimits(UserLimits):
    running: PositiveInt = 10
    queued: PositiveInt = 10
    minute: NonNegativeInt = 20
    hour: NonNegativeInt = 0
    day: NonNegativeInt = 0
    files: PositiveInt = 100
    file_kib: PositiveInt = 5120
    total_kib: PositiveInt = 20480
    timeout: PositiveInt = 600


Access = Literal["public", "user", "admin"]


class Security(BaseModel):
    model_config = ConfigDict(extra="forbid")
    guest: Limits = Field(default_factory=Limits)
    user: UserLimits = Field(default_factory=UserLimits)
    admin: AdminLimits = Field(default_factory=AdminLimits)
    login_attempts: PositiveInt = 10
    login_seconds: PositiveInt = 300
    register_attempts: PositiveInt = 5
    register_seconds: PositiveInt = 3600
    api_minute: PositiveInt = 120
    request_kib: PositiveInt = 22528
    ip_minute: NonNegativeInt = 10
    ip_day: NonNegativeInt = 200
    queue_total: PositiveInt = 50
    queue_worker: PositiveInt = 20
    local_access: Access = "public"
    remote_access: Access = "admin"
    worker_access: dict[str, Access] = Field(default_factory=dict)
    worker_users: dict[str, list[str]] = Field(default_factory=dict)
    disk_warn: PositiveInt = 80
    disk_clean: PositiveInt = 90
    disk_stop: PositiveInt = 95
    min_free_mib: NonNegativeInt = 1024
    pressure_seconds: PositiveInt = 30
    sweep_seconds: PositiveInt = 300
    audit_days: PositiveInt = 30
    legacy_system_scope: bool = False
    running_total: PositiveInt = 50
    systemd_scope: bool = True
    cpu_percent: PositiveInt = 200
    memory_mib: PositiveInt = 2048
    tasks_max: PositiveInt = 256
    heap_mib: PositiveInt = 1024
    work_mib: PositiveInt = 1024
    poll_seconds: PositiveInt = 2
    log_lines: PositiveInt = 5000
    line_chars: PositiveInt = 4096

    @model_validator(mode="after")
    def check_thresholds(self):
        if not self.disk_warn <= self.disk_clean <= self.disk_stop <= 100:
            raise ValueError("磁盘阈值须满足 warn <= clean <= stop <= 100")
        if self.heap_mib >= self.memory_mib:
            raise ValueError("Java 堆必须小于任务内存")
        return self

    def allows(self, worker, role, owner):
        if role == "admin":
            return True
        if worker.id in self.worker_users:
            return role == "user" and owner in self.worker_users[worker.id]
        default = self.local_access if worker.kind == "local" else self.remote_access
        scope = self.worker_access.get(worker.id, default)
        return scope == "public" or (scope == "user" and role == "user")
