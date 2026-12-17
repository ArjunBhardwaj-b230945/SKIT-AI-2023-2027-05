from collections import defaultdict
from datetime import datetime, timezone
import math
from threading import Lock
import time
from typing import Any
import uuid

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware


class APIPerformanceMonitor:
    """
    Thread-safe in-memory tracker for API response latencies, throughput, and error rates.
    Supports the API Testing & Performance sprint by exposing real-time endpoint metrics.
    """

    def __init__(self, max_samples_per_route: int = 500) -> None:
        self._lock = Lock()
        self._max_samples = max_samples_per_route
        self._started_at = datetime.now(timezone.utc)
        self._stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "count": 0,
                "error_count": 0,
                "total_ms": 0.0,
                "min_ms": float("inf"),
                "max_ms": 0.0,
                "samples_ms": [],
                "last_status": 200,
                "last_seen_at": None,
            }
        )

    def record(self, method: str, path: str, status_code: int, duration_ms: float) -> None:
        """Record a completed HTTP request's timing and status."""
        route_key = f"{method.upper()} {path}"
        with self._lock:
            entry = self._stats[route_key]
            entry["count"] += 1
            if status_code >= 400:
                entry["error_count"] += 1
            entry["total_ms"] += duration_ms
            entry["min_ms"] = min(entry["min_ms"], duration_ms)
            entry["max_ms"] = max(entry["max_ms"], duration_ms)
            entry["last_status"] = status_code
            entry["last_seen_at"] = datetime.now(timezone.utc).isoformat()

            samples: list[float] = entry["samples_ms"]
            samples.append(duration_ms)
            if len(samples) > self._max_samples:
                samples.pop(0)

    def get_snapshot(self) -> dict[str, Any]:
        """Compute aggregated summary and per-endpoint latency percentiles."""
        with self._lock:
            total_requests = 0
            total_errors = 0
            total_duration = 0.0
            endpoints: dict[str, dict[str, Any]] = {}

            for route_key, entry in sorted(self._stats.items()):
                count = entry["count"]
                errors = entry["error_count"]
                total_requests += count
                total_errors += errors
                total_duration += entry["total_ms"]

                samples = sorted(entry["samples_ms"])
                p95 = 0.0
                if samples:
                    idx = min(len(samples) - 1, math.ceil(0.95 * len(samples)) - 1)
                    p95 = samples[idx]

                endpoints[route_key] = {
                    "count": count,
                    "error_count": errors,
                    "error_rate_percent": round((errors / count) * 100.0, 2) if count else 0.0,
                    "avg_ms": round(entry["total_ms"] / count, 2) if count else 0.0,
                    "min_ms": round(entry["min_ms"], 2) if entry["min_ms"] != float("inf") else 0.0,
                    "max_ms": round(entry["max_ms"], 2),
                    "p95_ms": round(p95, 2),
                    "last_status": entry["last_status"],
                    "last_seen_at": entry["last_seen_at"],
                }

            return {
                "uptime_since": self._started_at.isoformat(),
                "total_requests": total_requests,
                "total_errors": total_errors,
                "overall_error_rate_percent": (
                    round((total_errors / total_requests) * 100.0, 2) if total_requests else 0.0
                ),
                "overall_avg_latency_ms": (
                    round(total_duration / total_requests, 2) if total_requests else 0.0
                ),
                "endpoints": endpoints,
            }

    def get_slow_routes(self, threshold_ms: float = 100.0) -> list[dict[str, Any]]:
        """Identify routes whose p95 or average latency exceeds the configured threshold."""
        snapshot = self.get_snapshot()
        slow: list[dict[str, Any]] = []
        for route, stats in snapshot["endpoints"].items():
            if stats["p95_ms"] > threshold_ms or stats["avg_ms"] > threshold_ms:
                slow.append({
                    "route": route,
                    "avg_ms": stats["avg_ms"],
                    "p95_ms": stats["p95_ms"],
                    "max_ms": stats["max_ms"],
                    "count": stats["count"],
                    "error_rate_percent": stats["error_rate_percent"],
                })
        return sorted(slow, key=lambda item: item["p95_ms"], reverse=True)

    def reset(self) -> None:
        """Reset recorded telemetry counters."""
        with self._lock:
            self._stats.clear()
            self._started_at = datetime.now(timezone.utc)


performance_monitor = APIPerformanceMonitor()


class RequestTimingMiddleware(BaseHTTPMiddleware):
    """
    ASGI middleware measuring request execution latency and attaching
    correlation/timing headers (X-Request-ID, X-Process-Time-Ms).
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id

        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000.0

        # Resolve route template when available so metrics group /auth/users/{user_id} cleanly
        route = request.scope.get("route")
        route_path = getattr(route, "path", request.url.path)

        performance_monitor.record(
            method=request.method,
            path=route_path,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = f"{duration_ms:.2f}"
        return response
