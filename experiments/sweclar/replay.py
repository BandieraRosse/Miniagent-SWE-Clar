"""Recheck a saved Pi patch without running the agent or touching the original session."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from runtime.task_runtime import OfficialTaskRuntime, load_task_runtime

from .verify import score


def replay(task, run_path, output):
    run = json.loads(run_path.read_text(encoding="utf-8"))
    if run["task_id"] != task.name:
        raise ValueError("Wrong task for this delivery")
    action = run["branches"]["coding"]["actions"][-1]
    delivery = action["delivery_session_id"]
    if not action["done"] or Path(delivery).name != delivery or delivery in ("", ".", ".."):
        raise ValueError("Expected a completed coding action")
    original = run_path.parent / "workdirs" / delivery / "_runtime"
    patch = (original / "task.patch").read_bytes()
    digest = "sha256:" + hashlib.sha256(patch).hexdigest()
    if digest != action["file_changes"]["patch_sha256"]:
        raise ValueError("Original patch differs from the recorded delivery")
    if output.resolve().is_relative_to(run_path.parent.resolve()) or output.resolve().is_relative_to(task.resolve()):
        raise ValueError("Replay must use a separate directory")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    stage = output / "_runtime"
    stage.mkdir(mode=0o700)
    (stage / "runtime.json").write_bytes((original / "runtime.json").read_bytes())
    (stage / "task.patch").write_bytes(patch)
    runtime = OfficialTaskRuntime(load_task_runtime(task), {})
    sid = "replay-" + uuid4().hex
    try:
        runtime.prepare(sid, output)
        result = runtime.run_verifier(sid, output, task)
        if result["snapshot"]["patch_sha256"] != digest:
            raise ValueError("Reconstructed patch changed")
        metrics = score(task, result)
        record = dict(task=task.name, source_session=run["session_id"], original_status=run["status"],
                      patch_sha256=digest, verification=result, metrics=metrics)
        (output / "result.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(digest, metrics["resolution_status"], metrics["official_gate_score"])
    finally:
        runtime.cleanup(sid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-dir", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    # Docker copies the patch as root. The unprivileged candidate UID needs read
    # access inside the container. The host copy stays inside a private 0700 tree.
    os.umask(0o022)
    replay(args.task_dir.resolve(), args.run.resolve(), args.output.resolve())
