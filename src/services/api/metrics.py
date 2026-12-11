import time

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from starlette.types import ASGIApp, Message, Receive, Scope, Send

BUCKETS_SECONDS = (0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0)

REQUESTS = Counter("http_requests_total", "Кількість оброблених запитів", ["method", "path", "code"])
DURATION = Histogram(
    "http_request_duration_seconds", "Тривалість обробки запиту, с", ["method", "path"], buckets=BUCKETS_SECONDS
)
IN_PROGRESS = Gauge("http_requests_in_progress", "Кількість запитів в обробці")

METRICS_PATH = "/metrics"


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST


class MetricsAndPodMiddleware:
    def __init__(self, app: ASGIApp, pod_name: str):
        self._app = app
        self._pod_header = (b"x-pod", pod_name.encode("latin-1", "replace"))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message.get("headers", []), self._pod_header]
            await send(message)

        if scope["path"] == METRICS_PATH:
            await self._app(scope, receive, send_wrapper)
            return

        method = scope["method"]
        started = time.perf_counter()
        IN_PROGRESS.inc()
        try:
            await self._app(scope, receive, send_wrapper)
        finally:
            IN_PROGRESS.dec()
            route = scope.get("route")
            path = route.path if route is not None else "unmatched"
            DURATION.labels(method, path).observe(time.perf_counter() - started)
            REQUESTS.labels(method, path, str(status)).inc()
