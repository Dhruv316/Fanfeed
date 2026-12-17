"""A real process: `python -m fanfeed` with the scheduler on, then SIGTERM (A12a step 1).

It starts the real service as a child process with the scheduler ON, the sample switch ON (no
network) and a database URL that points at a closed local port (nothing listens: the pool cannot
connect, which the service must survive). It waits until the scheduler runner is up, sends
SIGTERM, and checks that the process stops cleanly within the platform's shutdown wait (30 s by
default on Render, see docs/BUILD_LOG.md). Only loopback is used. POSIX only: Windows has no
SIGTERM to send, and the owner's Windows run stops with Ctrl+C through the same lifespan.
"""

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from tests.unit.conftest import FLASHSCORE_SAMPLES

ROOT = Path(__file__).resolve().parents[2]
NEEDED = "live_list_live_20261213-153824.txt"
PASSWORD = "pw-made-up-sigterm-77"
RENDER_SHUTDOWN_WAIT_SECONDS = 30.0

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM cannot be sent on Windows"),
    pytest.mark.skipif(
        not (FLASHSCORE_SAMPLES / NEEDED).is_file(),
        reason="the real Flashscore samples are not present (the replay switch needs them)",
    ),
]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _health_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as reply:
            return bool(reply.status == 200)
    except OSError:
        return False


def test_sigterm_stops_the_wired_service_cleanly_and_in_time(tmp_path: Path) -> None:
    port = _free_port()
    log_path = tmp_path / "service.log"
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PORT": str(port),
        "FANFEED_ENVIRONMENT": "local",
        "FANFEED_LOG_LEVEL": "INFO",
        "FANFEED_SCHEDULER_ENABLED": "true",
        "FANFEED_SCHEDULER_START_DELAY_SECONDS": "0",
        "FANFEED_SOURCES_FROM_SAMPLES": "true",
        "DATABASE_URL": f"postgresql://postgres:{PASSWORD}@127.0.0.1:1/postgres",
    }
    with log_path.open("w") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "fanfeed"], cwd=ROOT, env=env, stdout=log, stderr=log
        )
        try:
            deadline = time.monotonic() + 40
            while not _health_ok(port):
                assert process.poll() is None, log_path.read_text()
                assert time.monotonic() < deadline, "the service did not answer /health"
                time.sleep(0.1)
            while "resuming:" not in log_path.read_text():  # the runner finished its start
                assert process.poll() is None, log_path.read_text()
                assert time.monotonic() < deadline, "the scheduler runner did not start"
                time.sleep(0.1)
            assert _health_ok(port)  # still 200 with the runner up and the database down
            sent = time.monotonic()
            process.send_signal(signal.SIGTERM)
            code = process.wait(timeout=RENDER_SHUTDOWN_WAIT_SECONDS)
            elapsed = time.monotonic() - sent
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    text = log_path.read_text()
    print(f"SIGTERM to exit: {elapsed:.2f} s")
    # uvicorn re-raises SIGTERM after a clean stop, so the status is 0 or "killed by SIGTERM".
    assert code in (0, -signal.SIGTERM), text
    assert elapsed < RENDER_SHUTDOWN_WAIT_SECONDS
    assert "shutdown_started" in text
    assert "shutdown_complete" in text  # the runner's own clean shutdown ran
    assert PASSWORD not in text
