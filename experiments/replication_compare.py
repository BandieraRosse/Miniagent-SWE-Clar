"""Compare the 0.5.3 and 0.6.6 policies on identical tasks, with no model calls."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

from .analyze_sweclar import paired
from .replication import SEED, STAGES
from .replication_report import MAIN_COMMIT, PAIRS, summarize_pairs
from .sweclar.grade import read
from .sweclar.plan import load_split

EXTRA_PAIRS = (("G1", "G0"), ("G2", "G1"), ("G2-W+", "G2"), ("G2-W+", "G0"))
LOCKED = ("model", "effort", "config_sha256", "rounds", "judge", "rubric", "judge_helper", "judge_profile")


def key(row):
    return row["task"], row["group"]


def index(rows):
    table = {key(row): row for row in rows}
    if len(table) != len(rows):
        raise ValueError("A task/strategy can only appear once per version")
    return table


def fixed_rows(rows, additions):
    """Replace only zero-response attempts with their designated sensitivity result."""
    table = index(rows)
    for pair, extra in index(additions).items():
        first = table[pair]
        if (first["cs"] is not None or first["ru"] is not None or first["rounds"] is not None
                or len(extra["attempts"]) != 2 or extra["attempts"][:-1] != first["attempts"]):
            raise ValueError("Supplement does not preserve a missing initial attempt")
        if first.get("input") and extra.get("input") != first["input"]:
            raise ValueError("Supplement changed the public task")
        table[pair] = extra
    return list(table.values())


def checked_tables(old_rows, new_rows, tasks, groups):
    old, new = index(old_rows), index(new_rows)
    expected = {(t, g) for t in tasks for g in groups}
    if set(new) != expected or not expected <= old.keys():
        raise ValueError("Incomplete cross-version design")
    seen, settings = {}, set()
    for table in (old, new):
        for pair in expected:
            row = table[pair]
            if (source := row.get("input")) and seen.setdefault(row["task"], source) != source:
                raise ValueError("Public inputs differ")
            if row.get("settings"):
                settings.add(tuple(row["settings"][k] for k in LOCKED))
    if len(settings) != 1 or set(seen) != set(tasks):
        raise ValueError("Missing input evidence or inconsistent model and judge settings")
    return old, new


def value(row, metric):
    if metric == "is":
        return int(row.get("resolved") is True)
    return row.get(metric)


def matched_changes(old, new, tasks, left, right, metric):
    """The old and new strategy gaps are calculated on the same four-way intersection."""
    cells = []
    for task in tasks:
        values = [value(rows[task, g], metric) for rows in (old, new) for g in (left, right)]
        if None not in values:
            cells.append(values)
    result = dict(planned=len(tasks), matched=len(cells))
    if not cells:
        return result
    old_gap = [a - b for a, b, _, _ in cells]
    new_gap = [c - d for _, _, c, d in cells]
    delta = [b - a for a, b in zip(old_gap, new_gap, strict=True)]
    result.update(old_left=mean(r[0] for r in cells), old_right=mean(r[1] for r in cells),
                  new_left=mean(r[2] for r in cells), new_right=mean(r[3] for r in cells),
                  old_gap=mean(old_gap), new_gap=mean(new_gap), change=mean(delta))
    if len(cells) >= 2:
        result["change_bootstrap95"] = paired(delta, SEED)["bootstrap95"]
    return result


def compare(old_rows, new_rows, tasks, groups, workflow_order):
    old, new = checked_tables(old_rows, new_rows, tasks, groups)
    pairs = [(a, b) for a, b in PAIRS + EXTRA_PAIRS if a in groups and b in groups]
    # Finite, seeded bootstrap samples depend on the order of the task vector.
    # Keep the original workflow order within a version and the split order across versions.
    if sorted(workflow_order) != sorted(tasks):
        raise ValueError("Workflow order does not cover the scheduled tasks")
    result = summarize_pairs(new_rows, workflow_order, groups, pairs)
    result["cross_version"] = {
        f"{a} vs {b}": {m: matched_changes(old, new, tasks, a, b, m) for m in ("cs", "ru", "is")}
        for a, b in pairs
    }
    return result


def historical_rows(load, folder, groups, tasks):
    """A partial old result may omit its hash. Check it against other runs of that same task."""
    prior = load(folder / "workflow-comparison-v5.json")["rows"]
    inputs = {}
    for name in ("formal-coverage", "dynamic-v4-holdout", "workflow-g0"):
        for row in load(folder / (name + ".json"))["rows"]:
            if row.get("input") and inputs.setdefault(row["task"], row["input"]) != row["input"]:
                raise ValueError("Historical task inputs differ")
            if row["group"] in {"G0", "G2"} and row["group"] in groups:
                prior.append(row)
    if set(inputs) != set(tasks):
        raise ValueError("Missing historical input fingerprints")
    for row in prior:
        if row.get("input") and inputs[row["task"]] != row["input"]:
            raise ValueError("Workflow input differs from historical task")
    return [dict(row, input=inputs[row["task"]]) for row in prior]


def historical_supplements(load, folder, groups):
    """Use the archived workflow controls plus only the matching static G2 control."""
    previous = load(folder / "workflow-network-v5.json")["supplemental_rows"]
    rows = [r for r in previous if r["group"] in groups]
    if "G2" in groups:
        extra = load(folder / "dynamic-v4-network.json")["supplemental_rows"]
        rows.extend(r for r in extra if r["group"] == "G2")
    return rows


def export(results, reports, supplements, include_history=False):
    hashes = {}

    def load(path):
        hashes[path.name] = sha256(path.read_bytes()).hexdigest()
        return read(path)

    cohorts = [load(path) for path in reports]
    stages = [d["stage"] for d in cohorts]
    if (len(stages) != len(set(stages)) or "refresh-dev" in stages
            or len(set(stages) & {"refresh-main", "refresh-core"}) != 1
            or any(d["provenance"]["core"] != MAIN_COMMIT or d.get("sensitivity") for d in cohorts)):
        raise ValueError("Expected one workflow comparison and optional controls for the same core")
    tasks = list(load_split("formal")) + list(load_split("holdout"))
    groups = tuple(g for stage in stages for g in STAGES[stage])
    new = [r for data in cohorts for r in data["rows"]]
    old = historical_rows(load, results, groups, tasks)
    workflow = next(c for c in cohorts if "G1" in STAGES[c["stage"]])
    primary = compare(old, new, tasks, groups, workflow["tasks"])
    if any(primary["contrasts"][k] != v for k, v in workflow["contrasts"].items()):
        raise ValueError("Within-version contrast differs from the frozen workflow report")
    data = dict(seed=SEED, sources=hashes, stages=stages, primary=primary)
    if supplements or include_history:
        additions = []
        for path in supplements:
            extra = load(path)
            if (not extra.get("sensitivity") or extra["stage"] not in stages
                    or extra["provenance"] != cohorts[stages.index(extra["stage"])]["provenance"]):
                raise ValueError("Unexpected sensitivity source")
            additions.extend(extra["supplemental_rows"])
        old_extra = historical_supplements(load, results, groups)
        data["supplement_counts"] = {"0.5.3": len(old_extra), "0.6.6": len(additions)}
        data["sensitivity"] = compare(fixed_rows(old, old_extra), fixed_rows(new, additions),
                                      tasks, groups, workflow["tasks"])
    return data


def save_report(path, data):
    """Keep the checksum identical on Windows, in WSL and in Git (eol=lf)."""
    encoded = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if path.exists():
        if path.read_bytes() != encoded:
            raise ValueError(f"Refusing to replace {path.name}")
        return
    with path.open("xb") as output:
        output.write(encoded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="+")
    parser.add_argument("--history", type=Path, default=Path(__file__).with_name("results"))
    parser.add_argument("--supplement", type=Path, action="append", default=[])
    parser.add_argument("--include-history-supplements", action="store_true",
                        help="Also calculate sensitivity when only the earlier core has network supplements")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = export(args.history, args.reports, args.supplement, args.include_history_supplements)
    save_report(args.output, data)
    for name, results in data["primary"]["cross_version"].items():
        print(name, [(key, cell["matched"], cell.get("change")) for key, cell in results.items()])


if __name__ == "__main__":
    main()
