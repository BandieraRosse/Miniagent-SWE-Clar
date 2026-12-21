"""Recreate either frozen 0.6.6 tree from the published sanitized files, without checking out a branch."""

import argparse
from hashlib import sha256
import json
from pathlib import Path


MAIN_COMMIT = "6a2dba3db19e6939fe35a0757d2a1d0caf4b5178"
SNAPSHOTS = {
    "dev": ("d94da62b95c65894e9ba09863f9c1b90c05a2454",
            "d5d5fd9282802ee7ea9af5be9312d13c3c18cda30e7b2c55682e7dec5fb21f35"),
    "formal": ("b18cc79f94bba1cd6ffe89e36b12ca542cbb6ed5",
               "7fda02b626253ee02cb507641621665b0aaed02979a35f5571f9232f5276e651"),
}
EXTRA = ("miniagent/clarification", "miniagent/structured.py", "miniagent/tools/strict.py",
         "experiments", "tests/test_sweclar.py", "tests/test_strict.py", "tests/test_replication.py",
         "tests/test_workflow_report.py", "tests/test_workflow_batch.py")
SPLITS = ("experiments/sweclar/split.json", "experiments/sweclar/dynamic.json")


def archive(commit, paths):
    # The original build appended the experiment files after the upstream tree.
    root = Path(__file__).resolve().parents[1] / "frozen"
    core = commit == MAIN_COMMIT
    kind = "formal" if core else next(k for k, pair in SNAPSHOTS.items() if pair[0] == commit)
    manifest = (root / (kind + ".json")).read_bytes()
    verify(kind, manifest)
    files = {}
    upstream = True
    for name in json.loads(manifest)["files"]:
        if name.startswith("experiments/"):
            upstream = False
        if core != upstream:
            continue
        path = root / kind / name
        if not path.is_file():
            path = root / "formal" / name
        files[name] = path.read_bytes()
    return files


def verify(kind, manifest):
    if sha256(manifest).hexdigest() != SNAPSHOTS[kind][1]:
        raise ValueError("Snapshot differs from the recorded experiment")


def build(kind):
    commit, _ = SNAPSHOTS[kind]
    files = archive(MAIN_COMMIT, ("miniagent", "tests"))
    extra = EXTRA + (("tests/test_replication_report.py",) if kind == "formal" else ())
    for name, data in archive(commit, extra).items():
        if name.endswith(".py") or name in SPLITS:
            if name in files:
                raise ValueError("Experiment must not replace an upstream file")
            files[name] = data
    hashes = {k: sha256(v).hexdigest() for k, v in files.items()}
    manifest = json.dumps(dict(main=MAIN_COMMIT, experiment=commit, files=hashes), indent=2).encode()
    verify(kind, manifest)
    files["snapshot.json"] = manifest
    return files


def materialize(kind, output):
    files = build(kind)
    output.mkdir(mode=0o700)
    for name, data in files.items():
        path = output / name
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open("xb") as stream:
            stream.write(data)
    print(kind, len(files) - 1, "files", SNAPSHOTS[kind][1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=tuple(SNAPSHOTS))
    parser.add_argument("output", type=Path, help="New directory under an existing parent")
    args = parser.parse_args()
    materialize(args.kind, args.output)


if __name__ == "__main__":
    main()
