"""Run durable document-processing jobs and expose worker metrics.

Usage:
    BLACKCOAT_DATABASE_URL=sqlite:///./var/dev.db python scripts/processing_worker.py --once
    BLACKCOAT_DATABASE_URL=... python scripts/processing_worker.py --metrics-port 9101

The worker is a separate process from the API. It scans, extracts (with bounded
OCR when needed) and publishes one job at a time. Files stay quarantined until
every required step succeeds.
"""

import argparse
import socket
import sys
import time
import uuid

from blackcoat.config import get_settings
from blackcoat.database import get_session_factory
from blackcoat.jobs import (
    claim_next_job,
    process_claimed_job,
    queue_stats,
    recover_expired_jobs,
)
from blackcoat.metrics import METRICS, start_metrics_server
from blackcoat.scan import build_scanner
from blackcoat.storage import build_storage


def run_once() -> bool:
    settings = get_settings()
    factory = get_session_factory()
    worker_id = f"{socket.gethostname()}:{uuid.uuid4().hex[:8]}"
    with factory() as db:
        recovered = recover_expired_jobs(db)
        if recovered:
            print(f"recovered {recovered} expired job lease(s)")
        job = claim_next_job(db, settings, worker_id)
        if job is None:
            METRICS.mark_run()
            return False
        started = time.monotonic()
        processed = process_claimed_job(
            db, job, build_storage(settings), build_scanner(settings), settings
        )
        elapsed = time.monotonic() - started
        METRICS.observe("job_duration", elapsed)
        METRICS.mark_run()
        if processed:
            print(f"job {job.id} for version {job.version_id}: {job.state}")
        else:
            print(f"job {job.id} was no longer owned by this worker")
        return True


def _queue_gauges() -> dict[str, float]:
    with get_session_factory()() as db:
        return queue_stats(db)


def main() -> int:
    parser = argparse.ArgumentParser(description="BlackCoat document-processing worker")
    parser.add_argument("--once", action="store_true", help="claim at most one job and exit")
    parser.add_argument("--interval", type=float, default=5.0, help="poll interval in seconds")
    parser.add_argument(
        "--metrics-port",
        type=int,
        default=0,
        help="serve /metrics on 127.0.0.1 at this port (0 disables)",
    )
    args = parser.parse_args()

    if args.metrics_port:
        start_metrics_server(args.metrics_port, _queue_gauges)
        print(f"metrics listening on http://127.0.0.1:{args.metrics_port}/metrics")

    if args.once:
        run_once()
        return 0
    try:
        while True:
            if not run_once():
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("worker stopped")
        return 0


if __name__ == "__main__":
    sys.exit(main())
