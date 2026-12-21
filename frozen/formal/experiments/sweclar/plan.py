"""Select matched tasks and counterbalance execution order before observing outcomes."""

import argparse
import json
from pathlib import Path
import random


GROUPS = ("G0", "G1", "G2-P", "G2")
DYNAMIC_GROUPS = ("G1", "G2", "G2-D")
WORKFLOW_GROUPS = ("G1", "G2-W", "G2-W+")
EXCLUDED = "SWECLAR-013"


def protocol_groups(version):
    return {4: DYNAMIC_GROUPS, 5: WORKFLOW_GROUPS}.get(version, GROUPS)


def plan(dataset, seed=20261219, pilot=5, formal=30):
    tasks = sorted(p.parent.name for p in (dataset / "tasks").glob("SWECLAR-*/environment.json")
                   if p.parent.name != EXCLUDED and json.loads(p.read_bytes())["profile"] == "python-web")
    if min(pilot, formal) < 1 or pilot + formal > len(tasks):
        raise ValueError("Insufficient eligible tasks for disjoint non-empty splits")
    rng = random.Random(seed)
    rng.shuffle(tasks)
    order = list(GROUPS)

    def split(names):
        rows = {}
        for index, task in enumerate(names):
            shift = index % len(order)
            if not shift:
                rng.shuffle(order)
            rows[task] = order[shift:] + order[:shift]
        return rows

    return {"seed": seed, "profile": "python-web", "excluded": [EXCLUDED],
            "pilot": split(tasks[:pilot]), "formal": split(tasks[pilot:pilot+formal])}


def dynamic_plan(dataset, original):
    """Use every remaining eligible task once. Never modify the original split."""
    if plan(dataset, original["seed"], len(original["pilot"]), len(original["formal"])) != original:
        raise ValueError("Original sampling frame has changed")
    used = set(original["pilot"]) | set(original["formal"]) | set(original["excluded"])
    unseen = sorted(p.parent.name for p in (dataset / "tasks").glob("SWECLAR-*/environment.json")
                    if p.parent.name not in used and json.loads(p.read_bytes())["profile"] == original["profile"])
    rng = random.Random(original["seed"] + 1)
    rng.shuffle(unseen)

    def rotate(order, shift):
        return order[shift:] + order[:shift]

    def assign(tasks):
        result = {}
        order = list(DYNAMIC_GROUPS)
        for i, task in enumerate(tasks):
            if i % 3 == 0:
                rng.shuffle(order)
            result[task] = rotate(order, i % 3)
        return result

    first = assign(original["pilot"])
    return dict(seed=original["seed"] + 1, dev1=first,
                dev2={t: rotate(order, 1) for t, order in first.items()}, holdout=assign(unseen))


def load_split(name):
    filename = "dynamic.json" if name in ("dev1", "dev2", "holdout") else "split.json"
    return json.loads(Path(__file__).with_name(filename).read_bytes())[name]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dynamic", action="store_true", help="Reproduce the protocol 4 split")
    args = parser.parse_args()
    if args.dynamic:
        result = dynamic_plan(args.dataset, json.loads(Path(__file__).with_name("split.json").read_bytes()))
    else:
        result = plan(args.dataset, args.seed)
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2)
            stream.write("\n")
    print(json.dumps(result))
