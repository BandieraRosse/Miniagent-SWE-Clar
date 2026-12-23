"""Audit 0.5.3 records in WSL and export numerical evidence without task contents."""
from pathlib import Path
import sys

from legacy_recover import (DEST, LIMIT, ORIGINAL, SOURCES, WALL, configure, matrix, plan,
                            preflight, read, save, selected, sha)
from recovery_extract import assess, confirmed


def activity(root, phases, evidence, batch):
    info = {}
    for phase in phases:
        folder = selected(root, phase)
        launch = read(folder / "launch.json")
        if (launch["source"] != SOURCES[batch] or launch["rounds"] != LIMIT
                or not 0 < launch["remaining"] <= WALL or read(folder / "status.json").get("exit") != 0):
            raise ValueError("Inconsistent stage launch")
        if phase != "clarify" and read(folder / "context.json")["sha256"] != sha(evidence):
            raise ValueError("Different interview")
        expected = dict(model="gpt-5.6-luna", reasoning_effort="high", max_completion_tokens=16384)
        calls = []
        for p in folder.glob("*.json"):
            calls.extend(read(p).get("request_settings", []))
        if not calls or any(s != expected for s in calls):
            raise ValueError("Unexpected client request")
        previous = []
        attempt = int(folder.name)
        for i in range(1, attempt):
            path = folder.parent / str(i) / "status.json"
            if path.exists():
                status = read(path)
                if status.get("exit") == 0:
                    raise ValueError("Earlier success")
                previous.append(status)
        info[phase] = dict(attempt=attempt, requests=len(calls), previous=previous,
                           script=launch["script"], seconds=read(folder / "status.json")["seconds"])
    return info


def one(task, group, batch, old, phases, profile):
    from experiments.sweclar.report import summarize
    key = task + "-" + group
    src, root = ORIGINAL / batch / key, DEST / key
    talk = selected(root, "clarify") if "clarify" in phases else src
    if talk != src and (src / "question-1.json").exists():
        if read(src / "question-1.json") != read(talk / "question-1.json"):
            raise ValueError("Lost original first proposal")
    frozen = talk / "frozen.json"
    dialogue = read(talk / "dialogue.json")
    exchanges = [read(p) for p in sorted(talk.glob("exchange-?.json"))]
    messages = read(frozen)["evidence"]["messages"]
    content = [v for x in exchanges for v in (x["question"], x["reply"])]
    if (len(exchanges) != dialogue["rounds"] or len(exchanges) > 3
            or [v.strip() for v in content] != [m["content"].strip() for m in messages] or (old.get("input")
            and old["input"] != sha(src / "inputs/input.json"))):
        raise ValueError("Invalid input or conversation")
    result = dict(task=task, group=group, batch=batch, stop=dialogue["stop"], rounds=len(exchanges),
                  question_chars=sum(len(x["question"]) for x in exchanges),
                  reply_chars=sum(len(x["reply"]) for x in exchanges),
                  recovery=activity(root, phases, frozen, batch))
    if "coding" in phases:
        evidence = confirmed(root / "verification", selected(root, "coding") / group)
    else:
        evidence = read(src / (group + "-evaluation/result.json"))
    implementation = summarize(evidence)
    if implementation.pop("task") != task:
        raise ValueError(key)
    result.update(implementation)
    result["ru"] = result["ru_passed"] / result["ru_count"]
    result["passes"] = sorted(k for k, v in evidence["metrics"]["per_slot_results"].items() if v["passed"])
    audit = selected(root, "audit") if "audit" in phases else src
    result.update(assess(task, audit / "audit.json", audit / "grading", profile))
    for field in ("cs", "ru"):
        if old[field] is not None and old[field] != result[field]:
            raise ValueError("Changed " + field)
    if old["ru"] is not None and old["resolved"] != result["resolved"]:
        raise ValueError("Changed IS")
    return result


def main(target):
    profile = preflight()["judge"]["pi_profile"]
    configure("workflow-comparison-v5")
    jobs, data, pending = plan(), [], []
    for (task, group), (batch, old) in sorted(matrix().items()):
        key = task + "-" + group
        phases = jobs[key][3] if key in jobs else []
        try:
            data.append(one(task, group, batch, old, phases, profile))
        except FileNotFoundError:
            if target != "inspect" or not phases:
                raise
            pending.append(key)
        except Exception:
            print("Failed validation", key, flush=True)
            raise
    print("validated", len(data), "pending", len(pending), "flags", sum(len(r["conflicts"]) for r in data))
    if target != "inspect":
        save(Path(target), data)


if __name__ == "__main__":
    main(sys.argv[1])
