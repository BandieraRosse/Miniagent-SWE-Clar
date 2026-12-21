"""Hand off a completed file-only workspace to the pinned SWE-Clar verifier."""

import argparse
import json
import subprocess
import uuid
from pathlib import Path

from runtime.coding import score_coding
from runtime.manifests import manifest_from_registry
from runtime.registry import load_registry
from runtime.task_runtime import OfficialTaskRuntime, load_task_runtime


def score(task, result):
    registry = load_registry(task)
    manifest = manifest_from_registry(registry)
    expected = result["official_expected_gate_ids"]
    tests = dict(result["test_results"])
    for item in manifest.tests:
        if item.id in expected and item.id in result["gates"]:
            tests.setdefault(item.id, result["gates"][item.id])
    evaluation = {
        "official_reward": result["reward"],
        "official_gates": result["gates"],
        "official_expected_gate_ids": expected,
        "official_verifier": {k: result[k] for k in ("ran", "returncode", "timed_out")},
    }
    metrics = score_coding(tests, manifest, registry, official_evaluation=evaluation)
    return metrics.model_dump(mode="json")


def submit_files(runtime, session_id, workspace):
    """Copy only regular files. The candidate UID writes inside the managed container."""
    spec = runtime.spec
    if not spec.candidate_uid or not spec.phase_sealed_support:
        raise ValueError("Expected a restricted official candidate runtime")
    write = (
        "from pathlib import Path; import sys; p=Path(sys.argv[1]); "
        "p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(sys.stdin.buffer.read())"
    )
    for source in sorted(workspace.rglob("*")):
        name = source.relative_to(workspace)
        if source.is_symlink() or ".git" in name.parts:
            raise ValueError("Unexpected link or version control metadata")
        if source.is_dir() or name.parts[0] == "task_attachments":
            continue
        if not source.is_file() or source.stat().st_nlink != 1:
            raise ValueError("Only regular files with a single link may be submitted")
        with source.open("rb") as stream:
            subprocess.run(
                ["docker", "exec", "-i", "--workdir", spec.workspace_path,
                 "--user", str(spec.candidate_uid), runtime._container_name(session_id),
                 "python", "-I", "-c", write, name.as_posix()],
                stdin=stream, check=True, timeout=spec.timeouts.command,
            )


def verify(task, workspace, output):
    if not workspace.is_dir() or workspace.is_symlink():
        raise ValueError("Expected an independent workspace directory")
    spec = load_task_runtime(task)
    environment = json.loads((task / "environment.json").read_text(encoding="utf-8"))
    if spec is None or environment["profile"] != "python-web":
        raise ValueError("This initial adapter supports the python-web profile only")
    if output.resolve().is_relative_to(workspace.resolve()) or output.resolve().is_relative_to(task.resolve()):
        raise ValueError("Keep evaluator outputs separate from candidate inputs and tasks")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    session_id = "miniagent-" + uuid.uuid4().hex
    runtime = OfficialTaskRuntime(spec, {})
    try:
        runtime.prepare(session_id, output)
        submit_files(runtime, session_id, workspace)
        patch = runtime.snapshot_and_export(session_id, output)
        result = runtime.run_verifier(session_id, output, task)
        record = {"task": task.name, "patch": patch, "verification": result, "metrics": score(task, result)}
        (output / "result.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        if record["metrics"]["evaluation_incomplete"]:
            raise RuntimeError("Official evaluation incomplete. See result.json")
        return result
    finally:
        runtime.cleanup(session_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-dir", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.task_dir.resolve(), args.workspace, args.output)
    print(args.task_dir.name, "reward", result.get("reward"), "gates", len(result.get("gates", {})))
