#!/usr/bin/env python3
"""Mutation testing for the SettleRail task (AC3).

Each mutant is one non-equivalent source change applied to the reference
implementation in solution/reference/settlerail. The full hidden grading suite
is re-run inside the task container; every mutant must be killed (non-zero
pytest exit). Results are written to docs/ac3-mutation.jsonl and summarised in
docs/mutation-report.md.
"""
import argparse
import json
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO / "environment" / "docker-compose.yaml"
PROJECT = "settlerail16932"
REFERENCE = REPO / "solution" / "reference" / "settlerail"
TESTS = REPO / "tests"
STAGING = REPO / ".mutants"
MUTANT_DEFS = REPO / "scripts" / "mutants16932.json"


def load_mutants():
    return json.loads(MUTANT_DEFS.read_text(encoding="utf-8"))


def _posix(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/")


def compose(args):
    base = ["docker", "compose", "-f", str(COMPOSE_FILE), "-p", PROJECT]
    return subprocess.run(base + args, capture_output=True, text=True, encoding="utf-8", errors="replace")


def check_mutants(mutants):
    problems = []
    for m in mutants:
        text = (REFERENCE / m["file"]).read_text(encoding="utf-8")
        count = text.count(m["old"])
        if count != 1:
            problems.append((m["id"], m["file"], count))
    return problems


def run_one(m):
    staging = STAGING / m["id"]
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "settlerail").mkdir(parents=True, exist_ok=True)
    for src in REFERENCE.glob("*.py"):
        shutil.copy2(src, staging / "settlerail" / src.name)
    target = staging / "settlerail" / m["file"]
    text = target.read_text(encoding="utf-8")
    mutated = text.replace(m["old"], m["new"], 1)
    if mutated == text:
        raise RuntimeError("mutation had no effect: " + m["id"])
    target.write_text(mutated, encoding="utf-8")
    inner = "cp /mutant/settlerail/*.py /app/settlerail/ && python -m pytest /tests/test_outputs.py -q --tb=no -p no:cacheprovider"
    cmd = ["run", "--rm", "-T",
           "-v", _posix(staging) + ":/mutant:ro",
           "-v", _posix(TESTS) + ":/tests:ro",
           "app", "bash", "-c", inner]
    started = time.time()
    proc = compose(cmd)
    elapsed = round(time.time() - started, 1)
    output = proc.stdout + "\n" + proc.stderr
    failed_tests = []
    summary_line = ""
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("FAILED") and "::" in stripped:
            name = stripped.split("::", 1)[1].split(" ")[0]
            if name not in failed_tests:
                failed_tests.append(name)
        if " passed" in stripped or " failed" in stripped:
            if " in " in stripped:
                summary_line = stripped
    exit_code = proc.returncode
    return {
        "id": m["id"],
        "file": m["file"],
        "operator": m["operator"],
        "description": m["description"],
        "killed": exit_code != 0,
        "pytest_exit": exit_code,
        "failed_count": len(failed_tests),
        "failed_tests": failed_tests[:8],
        "summary_line": summary_line,
        "elapsed_seconds": elapsed,
        "run_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }, output


def write_report(results, report_path: Path, jsonl_path: Path):
    total = len(results)
    killed = sum(1 for r in results if r["killed"])
    lines = []
    lines.append("# AC3 Mutation Testing Report")
    lines.append("")
    lines.append("- Task: SettleRail B4 blockchain settlement (pid 16932)")
    lines.append("- Method: single non-equivalent source mutation applied to the reference implementation; full hidden grading suite re-run inside the task container against PostgreSQL 16")
    lines.append("- Mutants defined: " + str(total))
    lines.append("- Mutants killed: " + str(killed))
    lines.append("- Mutation score: " + str(round(100.0 * killed / total if total else 0.0, 1)) + "%")
    lines.append("- Machine-readable log: [docs/ac3-mutation.jsonl](ac3-mutation.jsonl)")
    lines.append("")
    lines.append("| ID | File | Operator | Mutation | Killed | Exit | Failed tests | Examples |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in results:
        lines.append(
            "| {id} | {file} | {op} | {desc} | {killed} | {exit} | {fc} | {ex} |".format(
                id=r["id"], file=r["file"], op=r["operator"], desc=r["description"],
                killed="yes" if r["killed"] else "no", exit=r["pytest_exit"],
                fc=r["failed_count"], ex=", ".join(r["failed_tests"][:3]) or "-",
            )
        )
    lines.append("")
    if results:
        lines.append("Last run summary lines:")
        lines.append("")
        for r in results:
            lines.append("- " + r["id"] + ": " + (r["summary_line"] or "(see jsonl)"))
    lines.append("")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    jsonl_path.write_text("\n".join(json.dumps(r, sort_keys=True) for r in results) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--only", default="")
    args = parser.parse_args(argv)
    mutants = load_mutants()
    if args.check:
        problems = check_mutants(mutants)
        if problems:
            print("MUTANT_CONTEXT_ERRORS", problems)
            return 2
        print("all " + str(len(mutants)) + " mutant contexts match exactly once")
        return 0
    problems = check_mutants(mutants)
    if problems:
        print("MUTANT_CONTEXT_ERRORS", problems)
        return 2
    selected = [m for m in mutants if not args.only or m["id"] in args.only.split(",")]
    up = compose(["up", "-d", "--wait", "db"])
    if up.returncode != 0:
        print(up.stdout + up.stderr)
        return 3
    jsonl_path = REPO / "docs" / "ac3-mutation.jsonl"
    report_path = REPO / "docs" / "mutation-report.md"
    results = []
    if jsonl_path.exists() and args.only:
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                results.append(json.loads(line))
        results = [r for r in results if r["id"] not in {m["id"] for m in selected}]
    for m in selected:
        record, output = run_one(m)
        results.append(record)
        results.sort(key=lambda r: r["id"])
        write_report(results, report_path, jsonl_path)
        print(json.dumps(record, sort_keys=True), flush=True)
        if not record["killed"]:
            print("SURVIVED " + m["id"] + " output tail:\n" + output[-2000:], flush=True)
    compose(["down", "-v", "--remove-orphans"])
    if STAGING.exists():
        shutil.rmtree(STAGING, ignore_errors=True)
    total = len(results)
    killed = sum(1 for r in results if r["killed"])
    print("MUTATION_SCORE {}/{} killed".format(killed, total))
    return 0 if killed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
