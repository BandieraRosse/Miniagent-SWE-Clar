"""Check the public export against every task without using models or Docker."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from prepare import prepare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    dataset = parser.parse_args().dataset.resolve(strict=True)
    tasks = sorted((dataset / "tasks").glob("SWECLAR-*"))
    if not tasks:
        raise ValueError("No SWE-Clar tasks")
    count = 0
    for task in tasks:
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / task.name
            record = prepare(dataset, task.name, output)
            workspace = output / "workspace"
            actual = {p.relative_to(workspace).as_posix() for p in workspace.rglob("*") if p.is_file()}
            if actual != set(record["files"]):
                raise ValueError(f"File manifest mismatch for {task.name}")
            for path in actual:
                src = Path(path)
                if src.parts[0] == "task_attachments":
                    original = task / "attachments" / src.relative_to("task_attachments")
                else:
                    original = task / "workspace" / src
                if (workspace / path).read_bytes() != original.read_bytes():
                    raise ValueError(f"File content mismatch for {task.name}")
            count += len(actual)
    print(len(tasks), "tasks,", count, "candidate files checked")


if __name__ == "__main__":
    main()
