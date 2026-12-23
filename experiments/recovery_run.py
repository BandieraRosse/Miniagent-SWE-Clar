"""Run only the absent stages of the December 0.6.6 matrix in a separate WSL tree.

Run this file directly with the frozen 0.6.6 interpreter. Docker verification
and grading are separate processes. No scores enter the dispatch decision.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

BASE = Path.home() / "research"
ORIGINAL = BASE / "sweclar-results"
DEST = ORIGINAL / "recovery-066-v1"
SOURCE = BASE / "miniagent-066-b18cc79"
RELEASE = BASE / "SWE-Clar"
CFG = BASE / "luna-013.json"
CAT = BASE / "sweclar-workflow-v5/catalog.json"
DATA = Path(__file__).resolve().parent / "results"
DEFAULTS = dict(rounds=80, stalls=6, network=300, retries=3, wall=2700)
CFG_HASH = "641f4c312ef9ffa382bd7e8308ebc629e25f6afb01deb21822c2041a619da947"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)


def plan():
    missing = read(DATA / "refresh-missing-066.json")
    rows = []
    for name in ("main", "static", "direct", "dev"):
        f = DATA / f"refresh-{name}-066.json"
        if name != "dev" and sha(f) != missing["sources"][f.name]:
            raise ValueError("Frozen result mismatch")
        for r in read(f)["rows"]:
            if r["ru"] is None:
                stage = "coding" if r["rounds"] is not None else "clarify"
            elif r["cs"] is None and (r["task"], r["group"]) == ("SWECLAR-009", "G0"):
                stage = "audit"
            else:
                continue
            rows.append((name, r["task"], r["group"], stage))
    return rows


def original(name, task, group):
    return ORIGINAL / f"refresh-{name}-066" / f"{task}-{group}"


def verify_environment():
    snapshot = read(SOURCE / "snapshot.json")
    if sha(CFG) != CFG_HASH or not snapshot["main"].startswith("6a2dba3"):
        raise ValueError("Snapshot or profile mismatch")
    for part, digest in snapshot["files"].items():
        if sha(SOURCE / part) != digest:
            raise ValueError("Changed frozen file")
    cfg = read(CFG)
    for profile in [cfg["candidate"], cfg["judge"]["pi_profile"]]:
        if profile["api_key_env"] != "SWECLAR_API_KEY" or profile["model"] != "gpt-5.6-luna":
            raise ValueError("Unexpected candidate or judge")
    for name, task, group, stage in plan():
        src = original(name, task, group)
        if (src / "frozen.json").exists() != (stage != "clarify"):
            raise ValueError("Unexpected available evidence")
        if read(src / "protocol.json")["rounds"] != 3:
            raise ValueError("Changed interview budget")
    return cfg


def client_for(pilot, config, key, settings, folder):
    from miniagent import core
    from experiments.sweclar import candidate
    from miniagent.sessions import Session

    core.COMMENTARY_LIMIT = settings["stalls"]
    # Separate per-stage private storage. Never copy it into a candidate workspace.
    os.environ["MINIAGENT_HOME"] = str(folder / "private-state")
    def new_session(*args, **kw):
        return Session(*args, **dict(kw, save=True))

    candidate.Session = new_session
    profile = config["candidate"]
    model = pilot.Config(provider="openai", base_url=profile["base_url"], model=profile["model"],
                         api_mode="chat", reasoning_effort="high", max_tokens=profile["model_max_output_tokens"],
                         timeout=settings["network"], max_retries=settings["retries"])
    return pilot.LoggedClient(model, key)


def record_branch(pilot, src, folder, client, redactor, settings, group, phase, context, label, validate=None):
    start = time.monotonic()
    offset = len(client.settings)
    stats = {}
    try:
        response = pilot.run_branch(client, src / "inputs", folder / label, group=group, phase=phase,
                                    context=context, redact=redactor, validate=validate, stats=stats,
                                    max_rounds=settings["rounds"])
    except Exception as exc:
        stats.update(error=type(exc).__name__, http=getattr(exc, "status", None),
                     seconds=time.monotonic()-start, requests=len(client.settings)-offset)
        save(folder / (label + "-error.json"), redactor.value(stats))
        raise
    response.update(seconds=time.monotonic()-start, request_settings=client.settings[offset:])
    save(folder / (label + ".json"), redactor.value(response))
    return response["answer"]


def run_stage(row, folder, phase, evidence, settings):
    sys.path[:0] = [str(SOURCE), str(RELEASE / "harness")]
    from experiments.sweclar import pilot

    name, task, group, _ = row
    src = original(name, task, group)
    task_path = RELEASE / "SWE-Clar/tasks" / task
    cfg = read(CFG)
    key = os.environ["SWECLAR_API_KEY"]
    redact = pilot.Redactor(key)
    client = client_for(pilot, cfg, key, settings, folder)
    call = partial(record_branch, pilot, src, folder, client, redact, settings, group)
    registry = pilot.load_registry(task_path)
    if phase == "clarify":
        customer = pilot.simulator(task_path, registry, cfg)
        def ask(condition, step, context, label, validate):
            return call(step, context, label, validate)
        def record(label, data):
            save(folder / (label + ".json"), redact.value(data))
        public = (src / "inputs/prompt.md").read_bytes().decode()
        result = pilot.clarify(group, public, ask, customer, 3, record, workflow_first=group in ("G2-W", "G2-W+"))
        record("frozen", {"evidence": result})
    elif phase == "coding":
        call(phase, {"frozen_context": read(evidence)}, group)
    else:
        qs = [{"ru_id": s.slot_id, "question": s.audit_question} for s in registry.slots]
        context = {"frozen_context": read(evidence), "audit_questions": qs}
        call(phase, context, "audit", lambda x: pilot.validate_audit_output(x, registry))


def invoke(row, phase, evidence, folder, settings, seconds):
    folder.mkdir(parents=True)
    start = time.monotonic()
    save(folder / "launch.json", dict(stage=phase, settings=settings, task=row[1], group=row[2],
                                     evidence=sha(evidence) if evidence else None, script=sha(Path(__file__))))
    cmd = [sys.executable, "-B", __file__, "child", "--index", str(plan().index(row)),
           "--phase", phase, "--folder", str(folder)]
    if evidence:
        cmd.extend(["--evidence", str(evidence)])
    try:
        r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=seconds)
        info = {"exit": r.returncode}
        if r.returncode:
            import re
            info["errors"] = re.findall(r"^([\w.]+(?:Error|Exception)):", r.stderr.decode(errors="replace"),
                                        re.MULTILINE)[-3:]
    except subprocess.TimeoutExpired:
        info = {"timeout": True}
    info["seconds"] = round(time.monotonic()-start, 2)
    save(folder / "status.json", info)
    print(row[1], row[2], phase, folder.name, info, flush=True)
    return info.get("exit") == 0


def stages(first):
    if first == "clarify":
        return ("clarify", "audit", "coding")
    return (first,)


def dispatch(row, attempt, settings):
    name, task, group, first = row
    parent = DEST / f"{task}-{group}"
    evidence = original(name, task, group) / "frozen.json" if first != "clarify" else None
    start = time.monotonic()
    for phase in stages(first):
        success = parent / (phase + ".json")
        if not success.exists():
            folder = parent / phase / str(attempt)
            if folder.exists():
                return
            remaining = settings["wall"] - (time.monotonic()-start)
            if remaining <= 0 or not invoke(row, phase, evidence, folder, settings, remaining):
                if phase != "audit":
                    return
                continue
            save(success, {"attempt": attempt, "seconds": read(folder / "status.json")["seconds"]})
        if phase == "clarify":
            evidence = parent / phase / str(read(success)["attempt"]) / "frozen.json"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["check", "run", "child", "endpoint"])
    parser.add_argument("--index", type=int)
    parser.add_argument("--phase", choices=["clarify", "audit", "coding"])
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--attempt", type=int, choices=[1, 2, 3], default=1)
    parser.add_argument("--workers", type=int, choices=range(1, 21), default=18)
    args = parser.parse_args()
    os.umask(0o077)
    os.environ["SWECLAR_RUNTIME_CATALOG"] = str(CAT)
    if args.mode == "child":
        return run_stage(plan()[args.index], args.folder, args.phase, args.evidence,
                         read(args.folder / "launch.json")["settings"])
    config = verify_environment()
    if args.mode == "endpoint":
        endpoint = config["candidate"]["base_url"].rstrip("/") + "/chat/completions"
        print(hashlib.sha256(endpoint.encode()).hexdigest()[:24])
        return
    rows = sorted(plan(), key=lambda row: (row[0] == "dev", row[-1] != "clarify", row[1]))
    print(len(rows), "incomplete candidates", flush=True)
    if args.mode == "run":
        os.environ["SWECLAR_API_KEY"] = sys.stdin.readline().strip()
        if not os.environ["SWECLAR_API_KEY"]:
            raise ValueError("Missing runtime key")
        settings = dict(DEFAULTS)
        if args.attempt > 1:
            settings.update(rounds=120, wall=4200, stalls=9, network=450)
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            list(pool.map(partial(dispatch, attempt=args.attempt, settings=settings), rows))


if __name__ == "__main__":
    main()
