"""Export the official release's candidate-visible inputs into a fresh directory."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path


def public_file(root: Path, name: Path) -> Path:
    if name.is_absolute() or ".." in name.parts:
        raise ValueError("Unsafe public input path")
    source = root / name
    if source.resolve(strict=True) != source or not source.is_file():
        raise ValueError("Expected a regular public file with no symlink components")
    return source


def export(task, initial, destination):
    if initial.public_test_paths or initial.visible_requirement_unit_ids:
        raise ValueError("Unexpected initial disclosure in the pinned SWE-Clar release")
    files = {}
    for item in initial.starter_code_paths:
        name = Path(item).relative_to("workspace")
        files[name] = public_file(task / "workspace", name)
    if not files:
        raise ValueError("No starter files")
    for item in initial.attachment_paths:
        name = Path(item).relative_to("task_attachments")
        target = Path("task_attachments") / name
        if target in files:
            raise ValueError("Attachment would overwrite starter code")
        files[target] = public_file(task / "attachments", name)

    destination.mkdir(parents=True, exist_ok=False)
    workspace = destination / "workspace"
    manifest = {}
    for name, source in files.items():
        target = workspace / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        manifest[name.as_posix()] = hashlib.sha256(target.read_bytes()).hexdigest()
    prompt = initial.public_task.encode("utf-8")
    (destination / "prompt.md").write_bytes(prompt)
    record = dict(task=task.name, prompt_sha256=hashlib.sha256(prompt).hexdigest(), files=manifest)
    (destination / "input.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return record


def prepare(dataset, task_id, destination):
    from runtime.registry import load_registry
    from runtime.task_input import build_initial_task_input

    if not re.fullmatch(r"SWECLAR-[0-9]{3}", task_id):
        raise ValueError("Invalid task ID")
    dataset, destination = dataset.resolve(strict=True), destination.resolve()
    if destination.is_relative_to(dataset):
        raise ValueError("Choose a fresh destination outside the dataset")
    task = dataset / "tasks" / task_id
    if task.resolve(strict=True) != task:
        raise ValueError("Unexpected symlink in task path")
    initial = build_initial_task_input(task, load_registry(task))
    return export(task, initial, destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    record = prepare(args.dataset, args.task, args.output)
    print(record["task"], len(record["files"]), "public files")


if __name__ == "__main__":
    main()
