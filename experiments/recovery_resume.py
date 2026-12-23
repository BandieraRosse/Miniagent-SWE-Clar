"""Fork only interrupted coding sessions into separate private attempt folders."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from recovery_run import (CFG, DEST, RELEASE, SOURCE, client_for, original, plan, read, save, sha,
                          verify_environment)
from recovery_verify import files


def resume_session(c, previous, destination, group, prompt, redact):
    from miniagent.sessions import Session, read_checkpoint
    checkpoint, = (previous / "private-state").glob("workspaces/*/sessions/*.json")
    data = read_checkpoint(checkpoint)
    prior_home = os.environ["MINIAGENT_HOME"]
    os.environ["MINIAGENT_HOME"] = str(previous / "private-state")
    old = Session(previous / group, "openai", "gpt-5.6-luna", save=False, redact=redact)
    try:
        old.load(checkpoint.stem, view=True)
        if old.messages != data["messages"]:
            raise ValueError("Cannot resume an incomplete tool transcript")
    finally:
        old.close()
        os.environ["MINIAGENT_HOME"] = prior_home
    if (data["status"] not in {"interrupted", "limit", "stalled", "awaiting_model"}
            or data["messages"][0]["content"] != prompt or data["active_turn"]["jobs"]
            or data["model"] != "gpt-5.6-luna" or data["provider"] != "openai"):
        raise ValueError("Session is not safe to resume")
    before = files(previous / group)
    shutil.copytree(previous / group, destination)
    if files(destination) != before:
        raise ValueError("Copy changed")
    new = Session(destination, "openai", data["model"], save=True, redact=redact)
    new.data = dict(data, workspace=str(destination), id=new.data["id"])
    new.data.pop("_journal_seq", None)
    new.save()
    meta = dict(previous=int(previous.name), messages=len(new.messages), files=before,
                prior_rounds=sum(m["role"] == "assistant" for m in new.messages),
                status=data["status"], stage=data.get("last_failure", {}).get("stage"))
    save(destination.parent / "resume.json", meta)
    return new


def continue_run(row, attempt):
    sys.path[:0] = [str(SOURCE), str(RELEASE / "harness")]
    from experiments.sweclar import candidate as c, pilot
    _, task, group, _ = row
    parent = DEST / f"{task}-{group}" / "coding"
    folder, prev = parent / str(attempt), parent / str(attempt-1)
    launch = read(folder / "launch.json")
    evidence = evidence_for(row)
    if launch["evidence"] != sha(evidence) or read(prev / "launch.json")["evidence"] != sha(evidence):
        raise ValueError("Frozen interview changed")
    policy, prompt = c.branch_prompt(group, "coding", {"frozen_context": read(evidence)})
    key = os.environ["SWECLAR_API_KEY"]
    ui = c.BrowserUI("trust")
    ui.redact = pilot.Redactor(key)
    client = client_for(pilot, read(CFG), key, launch["settings"], folder)
    dest = folder / group
    session = resume_session(c, prev, dest, group, prompt, ui.redact)
    manager = c.ProcessManager(dest, ui.approve, ui.redact)
    before = len(session.messages)
    start = time.monotonic()
    try:
        tools = c.StrictToolRegistry(dest, manager, ui.approve, ui.redact, lambda: "trust")
        fixed = [{"role": "system", "content": c.instruction("instructions") + "\n\n" + policy + "\n" + c.LANGUAGE}]
        agent = c.Agent(client, session, tools, fixed, ui, max_rounds=launch["settings"]["rounds"])
        if not agent.run(None, interactive=False):
            raise RuntimeError("Coding stopped")
        item = dict(answer=session.messages[-1]["content"], task=task, usage=session.data["usage"],
                    request_settings=client.settings, repaired=False, seconds=time.monotonic()-start,
                    tool_calls=sum(m["role"] == "tool" for m in session.messages[before:]))
        save(folder / (group + ".json"), ui.redact.value(item))
    finally:
        manager.close()
        session.close()
        ui.close()


def evidence_for(row):
    name, task, group, stage = row
    root = DEST / f"{task}-{group}"
    if stage == "clarify":
        return root / "clarify" / str(read(root / "clarify.json")["attempt"]) / "frozen.json"
    return original(name, task, group) / "frozen.json"


def process(job):
    row, attempt = job
    _, task, group, _ = row
    parent = DEST / f"{task}-{group}"
    folder = parent / "coding" / str(attempt)
    folder.mkdir()
    settings = dict(rounds=120, stalls=9, network=450, retries=3, wall=4200)
    save(folder / "launch.json", dict(task=task, group=group, stage="coding", settings=settings,
                                      evidence=sha(evidence_for(row)), script=sha(Path(__file__))))
    print(task, group, "resuming", attempt, flush=True)
    start = time.monotonic()
    try:
        cmd = [sys.executable, "-B", __file__, "child", str(plan().index(row)), str(attempt)]
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=settings["wall"])
        import re
        errors = re.findall(r"^([\w.]+(?:Error|Exception)):", proc.stderr.decode(errors="replace"), re.M)[-3:]
        result = dict(exit=proc.returncode, errors=errors)
    except subprocess.TimeoutExpired:
        result = {"timeout": True}
    result["seconds"] = round(time.monotonic()-start, 2)
    save(folder / "status.json", result)
    if result.get("exit") == 0:
        save(parent / "coding.json", dict(attempt=attempt, seconds=result["seconds"]))
    print(task, group, result, flush=True)


def pending():
    for row in plan():
        _, task, group, stage = row
        parent = DEST / f"{task}-{group}"
        if stage == "audit" or (parent / "coding.json").exists():
            continue
        for attempt in [2, 3]:
            prev = parent / "coding" / str(attempt-1)
            if (parent / "coding" / str(attempt)).exists() or not (prev / "status.json").exists():
                continue
            if read(prev / "status.json").get("exit") != 0 and (prev / group).is_dir():
                yield row, attempt


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "child":
        continue_run(plan()[int(sys.argv[2])], int(sys.argv[3]))
    else:
        verify_environment()
        os.environ["SWECLAR_API_KEY"] = sys.stdin.readline().strip()
        if not os.environ["SWECLAR_API_KEY"]:
            raise ValueError("Missing key")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(process, list(pending())))
