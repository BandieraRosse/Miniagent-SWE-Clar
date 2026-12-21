"""Read saved results without importing a client or contacting a model."""

import argparse
import json
from pathlib import Path
from statistics import mean


def summarize(record):
    if "branches" in record:
        metrics = (record["branches"].get("coding") or {}).get("metrics")
        task = record["task_id"]
        if record["status"] != "succeeded" or not metrics:
            raise ValueError(f"Missing or unfinished coding evaluation for {task}")
    else:
        task, metrics = record["task"], record["metrics"]
    if metrics["evaluation_incomplete"]:
        raise ValueError(f"Incomplete evaluation for {task}")
    units = metrics["per_slot_results"]
    if not units or any(unit["missing_or_skipped"] for unit in units.values()):
        raise ValueError(f"Incomplete RU coverage for {task}")
    return {
        "task": task, "resolved": metrics["resolved"],
        "ru_passed": sum(unit["passed"] is True for unit in units.values()),
        "ru_count": len(units),
    }


def aggregate(records):
    rows = [summarize(record) for record in records]
    if not rows or len({r["task"] for r in rows}) != len(rows):
        raise ValueError("Supply exactly one result per task for a single experiment group")
    return {
        "tasks": rows,
        "task_pass_rate": mean(int(row["resolved"]) for row in rows),
        "ru_pass_rate": mean(row["ru_passed"] / row["ru_count"] for row in rows),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, nargs="+")
    options = parser.parse_args()
    print(json.dumps(aggregate(json.loads(p.read_text(encoding="utf-8")) for p in options.results), indent=2))
