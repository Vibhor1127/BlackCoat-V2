"""Small dependency-free Prometheus metrics endpoint for the worker.

The API is not the only process that must be observable. The worker exposes
its own counters and the authoritative queue depth from PostgreSQL on a
loopback-only HTTP port.
"""

import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: Counter[str] = Counter()
        self._timings: dict[str, list[float]] = {}
        self.last_run_at: float | None = None

    def inc(self, name: str, value: int = 1) -> None:
        with self._lock:
            self._counters[name] += value

    def observe(self, name: str, seconds: float) -> None:
        with self._lock:
            samples = self._timings.setdefault(name, [])
            samples.append(seconds)
            if len(samples) > 256:
                del samples[: len(samples) - 256]

    def mark_run(self) -> None:
        with self._lock:
            self.last_run_at = time.time()

    def render(self, gauges: dict[str, float] | None = None) -> str:
        lines: list[str] = []
        with self._lock:
            for name, value in sorted(self._counters.items()):
                lines.append(f"# TYPE blackcoat_{name} counter")
                lines.append(f"blackcoat_{name} {value}")
            for name, samples in sorted(self._timings.items()):
                ordered = sorted(samples)
                for quantile, position in (("0.5", 0.5), ("0.95", 0.95)):
                    index = min(len(ordered) - 1, int(len(ordered) * position))
                    lines.append(
                        f'blackcoat_{name}_seconds{{quantile="{quantile}"}} {ordered[index]:.4f}'
                    )
            if self.last_run_at is not None:
                lines.append(f"blackcoat_worker_last_run_timestamp_seconds {self.last_run_at:.0f}")
        for name, value in sorted((gauges or {}).items()):
            lines.append(f"# TYPE blackcoat_{name} gauge")
            lines.append(f"blackcoat_{name} {value}")
        return "\n".join(lines) + "\n"


METRICS = Metrics()


def start_metrics_server(port: int, gauge_reader: object) -> ThreadingHTTPServer:
    """Serve `/metrics` and `/healthz` on 127.0.0.1 with no external bind."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
            if self.path == "/healthz":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"ok\n")
                return
            if self.path != "/metrics":
                self.send_response(404)
                self.end_headers()
                return
            try:
                gauges = gauge_reader()  # type: ignore[operator]
            except Exception:
                gauges = {}
            payload = METRICS.render(gauges).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
