"""Validate saved interviews and export numeric results for the 0.5.3 workflow study."""

import argparse
from pathlib import Path

from .dynamic_report import replay, summarize
from .pilot_status import _checks, _folder, _observed, supplemental_folder, turn_lengths
from .resume_workflow import interrupted
from .sweclar.grade import read, save_once
from .sweclar.plan import WORKFLOW_GROUPS, load_split
from .sweclar.workflow_batch import SEED, assignments
from .workflow_network import eligible


PAIRS = (("G2-W+", "G2-W"), ("G2-W+", "G1"), ("G2-W", "G1"))


def dispatch_history(root, rows):
    """Reconstruct each dispatch from successive pending sets, independent of file mtimes."""
    statuses = {r["task"] + "-" + r["group"]: r["attempts"][-1] for r in rows}
    starts = {int(p.stem[6:]) for p in root.glob("start-*.json")}
    if not starts or starts != {int(p.stem[4:]) for p in root.glob("end-*.json")}:
        raise ValueError("Incomplete dispatch records")
    later, history = set(), []
    for stamp in sorted(starts, reverse=True):
        start = read(root / f"start-{stamp}.json")
        end = read(root / f"end-{stamp}.json")
        pending = {task + "-" + group for _, task, group in start["pending"]}
        if not later <= pending <= statuses.keys() or len(pending) != len(start["pending"]):
            raise ValueError("Dispatch changed or duplicated a condition")
        names = sorted(pending - later)
        complete = sum(statuses[n]["complete"] for n in names)
        if (end["remaining"] != len(later) or end["started"] != len(names)
                or end["failures"] != len(names) - complete or end["peak"] > start["workers"]):
            raise ValueError("Dispatch counts differ from archived attempts")
        history.append(dict(start_ns=str(stamp), workers=start["workers"], ramp=start["ramp"], peak=end["peak"],
                            seconds=end["seconds"], reason=end["reason"], initial_complete=complete,
                            conditions=names, interrupted=[n for n in names if interrupted(root / n)]))
        later = pending
    if later != statuses.keys():
        raise ValueError("Dispatch did not cover all conditions")
    return history[::-1]


def condition(root, task, group, checks):
    folder, attempts = _folder([root], task, group)
    _checks(folder, task, group, checks)
    row = _observed(folder, task, group)
    if attempts[0]["complete"] and (row["ru"] is None or row["cs"] is None):
        raise ValueError("Completed condition missing results")
    row["attempts"] = attempts
    row["conflicts"] = sorted(path.stem for path in folder.glob("grading/RU-???.json")
                              if read(path)["verdict"]["reference_conflict"])
    if row["rounds"] is not None:
        lengths = turn_lengths(folder, row, verify_exchanges=True)
        row.update(question_chars=sum(lengths["questions"]), reply_chars=sum(lengths["replies"]))
        if group in WORKFLOW_GROUPS[1:]:
            row.update(replay(folder, group, row["rounds"]))
    return row


def historical(direct, formal, holdout):
    """Fill the 19 missing G0 assignments, never overwrite any earlier outcome."""
    if direct["stage"] != "direct" or formal["tasks"] != list(load_split("formal")):
        raise ValueError("Expected original formal batch and G0 extension")
    if holdout["split"] != "holdout" or holdout["tasks"] != list(load_split("holdout")):
        raise ValueError("Expected original holdout")
    if set(direct["tasks"]) != set(holdout["tasks"]):
        raise ValueError("Wrong G0 tasks")
    groups = ("G0", "G1", "G2")
    rows = [r for batch in (formal, holdout, direct) for r in batch["rows"] if r["group"] in groups]
    tasks = formal["tasks"] + holdout["tasks"]
    return summarize(rows, tasks, SEED, groups=groups, pairs=(("G1", "G0"), ("G2", "G1"), ("G2", "G0")))


def network_rows(root, extra, tasks, rows, checks):
    if (read(root / "manifest.json") != read(extra / "manifest.json")
            or eligible(root, tasks) != read(extra / "supplement.json")):
        raise ValueError("Network supplement changed protocol or conditions")
    added = []
    for index, row in enumerate(rows):
        task, group = row["task"], row["group"]
        if supplemental_folder(root, extra, task, group).parent == extra:
            supplement = condition(extra, task, group, checks)
            supplement["attempts"] = row["attempts"] + supplement["attempts"]
            rows[index] = supplement
            added.append(supplement)
    expected = {r["task"] + "-" + r["group"] for r in added}
    if not expected or expected != {p.name for p in extra.iterdir() if p.is_dir()}:
        raise ValueError("Wrong network supplement coverage")
    return added


def export(root, supplement=None):
    manifest = read(root / "manifest.json")
    stage = manifest["stage"]
    tasks = assignments(stage)
    version = 2 if stage == "direct" else 5
    if (manifest["protocol"] != version or manifest["tasks"] != tasks or manifest["order"] != list(tasks)
            or manifest["rounds"] != 3 or not manifest["score"]):
        raise ValueError("Unexpected protocol, assignment or order")
    expected = {f"{task}-{g}" for task, order in tasks.items() for g in order}
    if {p.name for p in root.iterdir() if p.is_dir()} != expected:
        raise ValueError("Missing or extra conditions")
    checks = {}
    rows = [condition(root, t, g, checks) for t, order in tasks.items() for g in order]
    if (checks["protocol"]["version"], checks["protocol"]["rounds"]) != (version, 3):
        raise ValueError("Inconsistent protocol")
    triple = stage == "comparison"
    if supplement is not None and (not triple or root.resolve() == supplement.resolve()):
        raise ValueError("Expected a separate comparison supplement")
    extra = network_rows(root, supplement, tasks, rows, checks) if supplement is not None else None
    groups = WORKFLOW_GROUPS if triple else next(iter(tasks.values()))
    data = dict(stage=stage, protocol=version, tasks=list(tasks), rows=rows,
                **summarize(rows, tasks, SEED, groups=groups, pairs=PAIRS if triple else ()))
    if extra is not None:
        del data["rows"]
        data.update(sensitivity=True, supplemental_rows=extra)
    if triple:
        data["dispatch"] = dispatch_history(supplement, extra) if extra is not None else dispatch_history(root, rows)
        data["seed"] = SEED
        data["splits"] = {}
        for name in ("formal", "holdout"):
            split = load_split(name)
            subset = [r for r in rows if r["task"] in split]
            data["splits"][name] = summarize(subset, split, SEED, groups=groups, pairs=PAIRS)
    if stage == "direct":
        results = Path(__file__).with_name("results")
        data["historical49"] = historical(data, read(results / "formal-coverage.json"),
                                         read(results / "dynamic-v4-holdout.json"))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--supplement", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = export(args.root, args.supplement)
    save_once(args.output, data)
    for name, values in data["groups"].items():
        print(name, values["cs"], values["ru"], values["passed"])


if __name__ == "__main__":
    main()
