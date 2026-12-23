"""Run only absent 0.5.3 branches from the original per-batch snapshots in WSL."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from recovery_run import BASE, CFG, CFG_HASH, DATA, ORIGINAL, RELEASE, read, record_branch, save, sha

DEST = ORIGINAL / "recovery-053-v1"
SOURCES = {
    "formal-v2": "miniagent-formal-source-v2b",
    "dynamic-v4-holdout": "miniagent-dynamic-v4",
    "workflow-g0": "miniagent-workflow-2031f29",
    "workflow-comparison-v5": "miniagent-workflow-ff97483",
}
LIMIT = sys.maxsize  # 0.5.3 uses range(1, max_rounds + 1), with no None option.
WALL = 1800
GROUPS = ["G0", "G1", "G2", "G2-W", "G2-W+"]


def matrix():
    records = {}
    for batch, filename in [("formal-v2", "formal-coverage"), ("dynamic-v4-holdout", "dynamic-v4-holdout"),
                            ("workflow-g0", "workflow-g0"), ("workflow-comparison-v5", "workflow-comparison-v5")]:
        for r in read(DATA / (filename + ".json"))["rows"]:
            if batch != "workflow-comparison-v5" and r["group"] not in ("G0", "G2"):
                continue
            key = r["task"], r["group"]
            if key in records:
                raise ValueError("Duplicate primary")
            records[key] = (batch, r)
    for batch, filename in [("formal-network", "formal-sensitivity"), ("dynamic-v4-network", "dynamic-v4-network"),
                            ("workflow-network-v5", "workflow-network-v5")]:
        for r in read(DATA / (filename + ".json"))["supplemental_rows"]:
            if batch != "workflow-network-v5" and r["group"] not in ("G0", "G2"):
                continue
            key = r["task"], r["group"]
            old = records[key][1]
            if old["cs"] is not None or old["ru"] is not None or None in (r["cs"], r["ru"]):
                raise ValueError("Not an empty network failure")
            records[key] = (batch, r)
    if len(records) != 245 or any((t, g) not in records for t, _ in records for g in GROUPS):
        raise ValueError("Missing group")
    return records


def plan():
    jobs = {}
    for (task, group), (batch, r) in matrix().items():
        stages = []
        if r["rounds"] is None and r["ru"] is None and r["cs"] is None:
            stages.append("clarify")
        if r["cs"] is None and not any("grade" in a for a in r["attempts"]):
            stages.append("audit")
        if r["ru"] is None:
            stages.append("coding")
        if stages:
            jobs[task + "-" + group] = (batch, task, group, stages)
    counts = [sum(p in j[3] for j in jobs.values()) for p in ("clarify", "audit", "coding")]
    if len(jobs) != 43 or counts != [2, 7, 40]:
        raise ValueError((len(jobs), counts))
    return jobs


def preflight():
    if sha(CFG) != CFG_HASH:
        raise ValueError("Changed profile")
    cfg = read(CFG)
    settings = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()
    for batch, source in SOURCES.items():
        manifest = read(ORIGINAL / batch / "manifest.json")
        if manifest["rounds"] != 3 or manifest["timeout"] != WALL:
            raise ValueError("Changed protocol")
        for name, digest in manifest["inputs"].items():
            if sha(BASE / source / name) != digest:
                raise ValueError(name)
    for key, (batch, task, group, stages) in plan().items():
        src = ORIGINAL / batch / key
        protocol = read(src / "protocol.json")
        if (protocol["task"] != task or protocol["group"] != group or protocol["config_sha256"] != settings
                or protocol["prompts_sha256"] != sha(src / "prompts.json") or protocol["rounds"] != 3
                or protocol["effort"] != "high" or protocol["model"] != "gpt-5.6-luna"):
            raise ValueError(key)
        for phase, path in (("clarify", "frozen"), ("audit", "audit"), ("coding", group)):
            if (phase in stages) == (src / (path + ".json")).is_file():
                raise ValueError((key, phase))
    return cfg


def configure(batch):
    inputs = read(ORIGINAL / batch / "manifest.json")["inputs"]
    catalog, = [p for p in inputs if p.endswith("/catalog.json")]
    os.environ["SWECLAR_RUNTIME_CATALOG"] = catalog
    sys.path[:0] = [str(BASE / SOURCES[batch]), str(RELEASE / "harness")]


def selected(root, phase):
    return root / phase / str(read(root / (phase + ".json"))["attempt"])


def generate(key, phase, attempt):
    batch, task, group, stages = plan()[key]
    configure(batch)
    from experiments.sweclar import pilot

    src = ORIGINAL / batch / key
    root = DEST / key
    folder = root / phase / str(attempt)
    cfg = read(CFG)
    profile = cfg["candidate"]
    token = os.environ["SWECLAR_API_KEY"]
    model = pilot.Config(provider="openai", base_url=profile["base_url"], model=profile["model"],
                         api_mode="chat", reasoning_effort="high", max_tokens=profile["model_max_output_tokens"])
    client = pilot.LoggedClient(model, token)
    redact = pilot.Redactor(token)
    call = partial(record_branch, pilot, src, folder, client, redact, {"rounds": LIMIT}, group)
    task_path = RELEASE / "SWE-Clar/tasks" / task
    registry = pilot.load_registry(task_path)
    if phase == "clarify":
        customer = pilot.simulator(task_path, registry, cfg)

        def ask(condition, step, context, label, validate):
            if label == "question-1" and (src / "question-1.json").exists():
                if (src / "exchange-1.json").exists() or (src / "dialogue.json").exists():
                    raise ValueError("Question already answered")
                original = read(src / "question-1.json")
                save(folder / "question-1.json", original)
                return original["answer"]
            return call(step, context, label, validate)

        def record(name, data):
            save(folder / (name + ".json"), redact.value(data))

        public = (src / "inputs/prompt.md").read_bytes().decode()
        evidence = pilot.clarify(group, public, ask, customer, 3, record, workflow_first=True)
        record("frozen", {"evidence": evidence})
        return
    frozen = (selected(root, "clarify") if "clarify" in stages else src) / "frozen.json"
    context = {"frozen_context": read(frozen)}
    save(folder / "context.json", {"sha256": sha(frozen)})
    if phase == "coding":
        call(phase, context, group)
    else:
        context["audit_questions"] = [{"ru_id": s.slot_id, "question": s.audit_question} for s in registry.slots]
        call(phase, context, "audit", lambda x: pilot.validate_audit_output(x, registry))


def invoke(key, phase, attempt, remaining):
    folder = DEST / key / phase / str(attempt)
    folder.mkdir(parents=True)
    start = time.monotonic()
    cmd = [sys.executable, "-B", __file__, "child", key, phase, str(attempt)]
    save(folder / "launch.json", dict(rounds=LIMIT, remaining=remaining, script=sha(Path(__file__)),
                                      started=time.time(), source=SOURCES[plan()[key][0]]))
    try:
        p = subprocess.run(cmd, timeout=remaining, stdin=subprocess.DEVNULL, capture_output=True)
        errors = re.findall(r"^([\w.]+(?:Error|Exception)):", p.stderr.decode(errors="replace"), re.MULTILINE)
        info = dict(exit=p.returncode, errors=errors[-3:])
    except subprocess.TimeoutExpired:
        info = dict(timeout=True)
    info["seconds"] = round(time.monotonic() - start, 2)
    save(folder / "status.json", info)
    print(key, phase, attempt, info, flush=True)
    return info.get("exit") == 0


def dispatch(keys, attempt):
    for key in keys:
        start = time.monotonic()
        for phase in plan()[key][-1]:
            root = DEST / key
            marker = root / (phase + ".json")
            if marker.exists():
                continue
            if (root / phase / str(attempt)).exists():
                raise ValueError("Attempt exists")
            remaining = WALL - (time.monotonic() - start)
            if remaining <= 0:
                break
            if invoke(key, phase, attempt, remaining):
                save(marker, dict(attempt=attempt))
            elif phase == "clarify":
                break


def main():
    os.umask(0o077)
    mode = sys.argv[1]
    if mode == "child":
        return generate(*sys.argv[2:])
    cfg = preflight()
    if mode == "endpoint":
        endpoint = cfg["candidate"]["base_url"].rstrip("/") + "/chat/completions"
        print(hashlib.sha256(endpoint.encode()).hexdigest()[:24])
        return
    jobs = defaultdict(list)
    for key, (_, task, _, stages) in plan().items():
        jobs[task].append(key)
    print(len(jobs), "tasks", sum(map(len, jobs.values())), "jobs", flush=True)
    if mode == "run":
        attempt, workers = map(int, sys.argv[2:])
        os.environ["SWECLAR_API_KEY"] = sys.stdin.readline().strip()
        if not os.environ["SWECLAR_API_KEY"] or not 1 <= workers <= 24 or not 1 <= attempt <= 5:
            raise ValueError("Invalid launch")
        order = sorted(jobs.values(), key=lambda keys: (-len(keys), keys))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(partial(dispatch, attempt=attempt), order))


if __name__ == "__main__":
    main()
