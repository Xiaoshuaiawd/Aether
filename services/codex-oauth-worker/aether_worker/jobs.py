from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable

from .models import (
    OAuthCredentials,
    RecoveryRequest,
    RecoveryStage,
    RecoveryStatus,
    TERMINAL_STATUSES,
    WorkerFailure,
    safe_error_message,
)


MAX_RETAINED_JOBS = 256
TERMINAL_TTL_SECONDS = 15 * 60


def run_recovery(
    _request: RecoveryRequest,
    _report_stage: Callable[[str, str | None], None],
) -> OAuthCredentials:
    raise WorkerFailure(
        "internal_error",
        "OAuth 协议执行器尚未初始化",
        stage=RecoveryStage.FAILED,
    )


@dataclass
class RecoveryJob:
    id: str
    status: RecoveryStatus = RecoveryStatus.QUEUED
    stage: str = RecoveryStage.QUEUED
    message: str = "等待执行"
    error_code: str | None = None
    http_status: int | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    credentials: OAuthCredentials | None = None

    def public_payload(self) -> dict:
        return {
            "job_id": self.id,
            "status": self.status.value,
            "stage": self.stage,
            "message": self.message,
            "error_code": self.error_code,
            "http_status": self.http_status,
            "created_at": int(self.created_at),
            "updated_at": int(self.updated_at),
        }


class JobRegistry:
    def __init__(self) -> None:
        self._jobs: OrderedDict[str, RecoveryJob] = OrderedDict()
        self._lock = threading.Lock()

    def create(self, request: RecoveryRequest) -> RecoveryJob:
        job = RecoveryJob(id=str(uuid.uuid4()))
        with self._lock:
            self._prune_locked()
            self._jobs[job.id] = job
        thread = threading.Thread(
            target=self._execute,
            args=(job.id, request),
            name=f"codex-oauth-{job.id[:8]}",
            daemon=True,
        )
        thread.start()
        return job

    def get(self, job_id: str) -> RecoveryJob | None:
        with self._lock:
            self._prune_locked()
            return self._jobs.get(job_id)

    def consume(self, job_id: str) -> tuple[RecoveryJob, OAuthCredentials | None] | None:
        with self._lock:
            self._prune_locked()
            job = self._jobs.get(job_id)
            if job is None or job.status not in TERMINAL_STATUSES:
                return None
            self._jobs.pop(job_id, None)
            credentials = job.credentials
            job.credentials = None
            return job, credentials

    def _report_stage(self, job_id: str, stage: str, message: str | None = None) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.status = RecoveryStatus.RUNNING
            job.stage = str(stage)
            job.message = (message or str(stage))[:500]
            job.updated_at = time.time()

    def _execute(self, job_id: str, request: RecoveryRequest) -> None:
        self._report_stage(job_id, RecoveryStage.NETWORK_PREFLIGHT, "正在检查网络")
        try:
            credentials = run_recovery(
                request,
                lambda stage, message=None: self._report_stage(job_id, stage, message),
            )
        except WorkerFailure as error:
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return
                job.status = (
                    RecoveryStatus.MANUAL_REQUIRED
                    if error.manual_required
                    else RecoveryStatus.FAILED
                )
                job.stage = (
                    RecoveryStage.MANUAL_REQUIRED
                    if error.manual_required
                    else RecoveryStage.FAILED
                )
                job.error_code = error.code
                job.http_status = error.http_status
                job.message = safe_error_message(error)
                job.updated_at = time.time()
            return
        except Exception as error:
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None:
                    return
                job.status = RecoveryStatus.FAILED
                job.stage = RecoveryStage.FAILED
                job.error_code = "internal_error"
                job.message = safe_error_message(error)
                job.updated_at = time.time()
            return
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.status = RecoveryStatus.SUCCEEDED
            job.stage = RecoveryStage.SUCCEEDED
            job.message = "OAuth 恢复成功"
            job.credentials = credentials
            job.updated_at = time.time()

    def _prune_locked(self) -> None:
        now = time.time()
        expired = [
            job_id
            for job_id, job in self._jobs.items()
            if job.status in TERMINAL_STATUSES
            and now - job.updated_at > TERMINAL_TTL_SECONDS
        ]
        for job_id in expired:
            self._jobs.pop(job_id, None)
        while len(self._jobs) >= MAX_RETAINED_JOBS:
            terminal_id = next(
                (
                    job_id
                    for job_id, job in self._jobs.items()
                    if job.status in TERMINAL_STATUSES
                ),
                None,
            )
            if terminal_id is None:
                raise RuntimeError("Worker 任务队列已满")
            self._jobs.pop(terminal_id, None)


registry = JobRegistry()

