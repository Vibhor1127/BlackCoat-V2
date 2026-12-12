"""Run durable document-processing jobs.

Usage:
    BLACKCOAT_DATABASE_URL=sqlite:///./var/dev.db python scripts/processing_worker.py --once

The worker is a separate process from the API. It scans, extracts and publishes
one job at a time. The file stays quarantined until every step succeeds.
"""

import argparse
import socket
import sys
import time
import uuid

from blackcoat.config import get_settings
from blackcoat.database import get_session_factory
from blackcoat.jobs import claim_next_job, process_claimed_job, recover_expired_jobs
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
            return False
        process_claimed_job(db, job, build_storage(settings), build_scanner(settings), settings)
        print(f"job {job.id} for version {job.version_id}: {job.state}")
        return True


def main() -> int:
    parser = argparse.ArgumentParser(description="BlackCoat document-processing worker")
    parser.add_argument("--once", action="store_true", help="claim at most one job and exit")
    parser.add_argument("--interval", type=float, default=5.0, help="poll interval in seconds")
    args = parser.parse_args()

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
