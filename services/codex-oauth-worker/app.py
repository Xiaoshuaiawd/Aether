from __future__ import annotations

import hmac
import os

from flask import Flask, jsonify, request

from aether_worker.jobs import registry
from aether_worker.models import RecoveryRequest, RecoveryStatus, TERMINAL_STATUSES


def create_app(*, testing: bool = False) -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = testing

    def authorized() -> bool:
        configured = os.environ.get("AETHER_OAUTH_WORKER_SHARED_SECRET", "")
        supplied = request.headers.get("Authorization", "")
        prefix = "Bearer "
        if not configured or not supplied.startswith(prefix):
            return False
        return hmac.compare_digest(supplied[len(prefix) :], configured)

    @app.before_request
    def require_private_auth():
        if request.path == "/health":
            return None
        if not authorized():
            return jsonify(error_code="worker_unauthorized", message="未授权"), 401
        return None

    @app.get("/health")
    def health():
        return jsonify(ok=True, service="aether-codex-oauth-worker")

    @app.post("/v1/preflight")
    def preflight():
        from aether_worker.models import WorkerFailure
        from aether_worker.preflight import run_preflight

        payload = request.get_json(silent=True) or {}
        proxy = payload.get("proxy") if isinstance(payload, dict) else None
        try:
            result = run_preflight(proxy)
            result.session.close()
            return jsonify(
                ok=True,
                status="succeeded",
                stage="network_preflight",
                checks=[check.__dict__ for check in result.checks],
            )
        except WorkerFailure as error:
            return jsonify(
                ok=False,
                status="failed",
                stage=error.stage,
                error_code=error.code,
                message=error.safe_message,
                http_status=error.http_status,
            ), 422

    @app.post("/v1/recoveries")
    def start_recovery():
        try:
            recovery_request = RecoveryRequest.from_json(request.get_json(silent=True))
            job = registry.create(recovery_request)
        except ValueError as error:
            return jsonify(error_code="invalid_request", message=str(error)), 400
        except RuntimeError:
            return jsonify(error_code="worker_busy", message="Worker 任务队列已满"), 503
        return jsonify(job_id=job.id, status=job.status.value, stage=job.stage), 202

    @app.get("/v1/recoveries/<job_id>")
    def recovery_status(job_id: str):
        job = registry.get(job_id)
        if job is None:
            return jsonify(error_code="job_not_found", message="任务不存在"), 404
        return jsonify(job.public_payload())

    @app.delete("/v1/recoveries/<job_id>")
    def consume_recovery(job_id: str):
        job = registry.get(job_id)
        if job is None:
            return jsonify(error_code="job_not_found", message="任务不存在"), 404
        if job.status not in TERMINAL_STATUSES:
            return jsonify(error_code="job_not_terminal", message="任务尚未完成"), 409
        consumed = registry.consume(job_id)
        if consumed is None:
            return jsonify(error_code="job_not_found", message="任务不存在"), 404
        terminal_job, credentials = consumed
        payload = terminal_job.public_payload()
        payload["credentials"] = credentials.as_dict() if credentials is not None else None
        return jsonify(payload)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8090)
