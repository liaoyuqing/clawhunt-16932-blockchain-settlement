#!/usr/bin/env python3
"""Local oracle runner (Harbor-equivalent) for the SettleRail task.

Builds the task image from environment/, runs the hidden grading suite inside
the app container against the compose PostgreSQL 16 service, and maps the
pytest exit code to the reward (0 -> 1, anything else -> 0). For the reference
variant solution/solve.sh is applied first.
"""
import argparse
import subprocess
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO / "environment" / "docker-compose.yaml"
PROJECT = "settlerail16932"


def posix(path):
    return str(path.resolve()).replace("\\", "/")


def run(cmd):
    print("+ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", choices=["baseline", "reference"], required=True)
    parser.add_argument("--log", default="")
    parser.add_argument("--no-build", action="store_true")
    args = parser.parse_args(argv)
    started = time.time()
    base = ["docker", "compose", "-f", str(COMPOSE_FILE), "-p", PROJECT]
    transcript = []

    def emit(text):
        print(text, flush=True)
        transcript.append(text)

    run(base + ["down", "-v", "--remove-orphans"])
    if not args.no_build:
        build = run(base + ["build", "app"])
        emit(build.stdout + build.stderr)
        if build.returncode != 0:
            emit("BUILD_EXIT=" + str(build.returncode))
            return 60
    up = run(base + ["up", "-d", "--wait", "db"])
    emit(up.stdout + up.stderr)
    if up.returncode != 0:
        return 61
    if args.variant == "baseline":
        inner = "python -m pytest /tests/test_outputs.py -q --tb=line"
    else:
        inner = "bash /solution/solve.sh && python -m pytest /tests/test_outputs.py -q --tb=short"
    cmd = base + ["run", "--rm", "-T", "-v", posix(REPO / "tests") + ":/tests:ro"]
    if args.variant == "reference":
        cmd += ["-v", posix(REPO / "solution") + ":/solution:ro"]
    cmd += ["app", "bash", "-c", inner]
    proc = run(cmd)
    emit(proc.stdout + ("\n" + proc.stderr if proc.stderr else ""))
    rc = proc.returncode
    reward = 1 if rc == 0 else 0
    run(base + ["down", "-v", "--remove-orphans"])
    elapsed = round(time.time() - started, 1)
    emit("\n=== grading summary ===\nvariant=" + args.variant + "\npytest_exit=" + str(rc) + "\nreward=" + str(reward) + "\nelapsed_seconds=" + str(elapsed) + "\n")
    if args.log:
        log_path = Path(args.log)
        if not log_path.is_absolute():
            log_path = REPO / log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("".join(transcript), encoding="utf-8")
        print("log written to " + str(log_path))
    return 0 if reward == 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
