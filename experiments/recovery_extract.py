"""Read-only WSL audit. Export scores and timings, never prompts, code, credentials or messages."""
from pathlib import Path
import sys

from recovery_run import (DATA, DEST, ORIGINAL, RELEASE, SOURCE, original, plan, read, save,
                          sha, stages, verify_environment)
from recovery_verify import files


def confirmed(path, work):
    from experiments.sweclar.report import summarize
    if files(work) != read(path / "files.json"):
        raise ValueError("Workspace has changed")
    result = read(path / "evaluation/result.json")
    row = summarize(result)
    if row != read(path / "verified.json"):
        raise ValueError("Verification result changed")
    return result


def coding(src, folder, task, group, stage):
    from experiments.sweclar.report import summarize
    if stage in {"coding", "clarify"}:
        work = selected(folder, "coding") / group
        result = confirmed(folder / "verification", work)
    else:
        result = read(src / f"{group}-evaluation/result.json")
    row = summarize(result)
    if row.pop("task") != task:
        raise ValueError("Task mismatch")
    slots = result["metrics"]["per_slot_results"]
    row["passes"] = sorted(k for k, v in slots.items() if v["passed"])
    row["ru"] = row["ru_passed"] / row["ru_count"]
    if stage == "coding":
        old = summarize(confirmed(folder / "interrupted", src / group))
        if old.pop("task") != task or old["ru_count"] != row["ru_count"]:
            raise ValueError("Mismatched interrupted workspace")
        row["interrupted"] = old
    return row


def selected(folder, phase):
    return folder / phase / str(read(folder / (phase + ".json"))["attempt"])


def assess(task, audit, grading, profile):
    from experiments.sweclar.grade import requests
    prompt = (RELEASE / "audit/understanding_judge.txt").read_text(encoding="utf-8")
    answer = read(audit)
    if answer["task"] != task:
        raise ValueError("Audit task mismatch")
    inputs = requests(RELEASE / "SWE-Clar/tasks" / task, answer["answer"])
    scores, conflicts = {}, []
    for payload in inputs:
        ru = payload["target_ru_id"]
        rec = read(grading / (ru + ".json"))
        v = rec["verdict"]
        if (rec["request"] != payload or rec["prompt"] != prompt or rec["model"] != profile["model"]
                or v["ru_id"] != ru or rec["complete"] != (not v["reference_conflict"])
                or v["score"] != {"correct": 1, "partial": .5, "incorrect": 0}[v["label"]]):
            raise ValueError("Inconsistent judgment")
        if v["reference_conflict"]:
            conflicts.append(ru)
            scores[ru] = None
        else:
            scores[ru] = v["score"]
    return dict(scores=scores, conflicts=sorted(conflicts),
                cs=None if conflicts else sum(scores.values()) / len(scores))


def understanding(src, folder, task, stage, profile):
    grading = src / "grading"
    answer = src / "audit.json"
    late = ORIGINAL / "late-066-W-900" / src.name / "grading"
    if stage in {"clarify", "audit"}:
        grading = folder / "grading"
        answer = selected(folder, "audit") / "audit.json"
        if sha(answer) != read(grading / "manifest.json")["answer"]:
            raise ValueError("Audit changed")
    elif late.is_dir():
        grading = late
    return assess(task, answer, grading, profile)


def recovery_chain(dest, group, evidence):
    """Verify byte-identical old files at fork and unchanged transcript prefixes."""
    from miniagent.sessions import read_checkpoint

    def checkpoint(folder):
        path, = (folder / "private-state").glob("workspaces/*/sessions/*.json")
        return read_checkpoint(path)

    chain = []
    while (dest / "resume.json").is_file():
        meta = read(dest / "resume.json")
        prev = dest.parent / str(meta["previous"])
        prior, after = checkpoint(prev), checkpoint(dest)
        launch = read(prev / "launch.json")
        status = read(prev / "status.json")
        if (meta["previous"] != int(dest.name)-1 or status.get("exit") == 0
                or launch["evidence"] != sha(evidence) or launch["group"] != group
                or meta["files"] != files(prev / group) or len(prior["messages"]) != meta["messages"]
                or prior["messages"] != after["messages"][:meta["messages"]]):
            raise ValueError("Changed coding checkpoint or mismatched frozen inputs")
        failure = prior.get("last_failure") or {}
        chain.append(dict(prior_rounds=meta["prior_rounds"], prefix_messages=meta["messages"],
                          prior_status=meta["status"], seconds=status["seconds"], settings=launch["settings"],
                          error_type=failure.get("error_type"), timed_out="timed out" in failure.get("error", "").lower()))
        dest = prev
    return chain[::-1]


def activity(folder, stage, evidence):
    records = {}
    for phase in stages(stage) if stage else []:
        dest = selected(folder, phase)
        meta = read(dest / "launch.json")
        if (phase != "clarify" and meta["evidence"] != sha(evidence)) or meta["group"] not in folder.name:
            raise ValueError("Different frozen interview")
        if read(dest / "status.json")["exit"] != 0:
            raise ValueError("Incomplete stage")
        records[phase] = dict(read(folder / (phase + ".json")), settings=meta["settings"], script=meta["script"])
        calls = []
        for path in dest.glob("*.json"):
            calls.extend(read(path).get("request_settings", []))
        expected = dict(model="gpt-5.6-luna", reasoning_effort="high", max_completion_tokens=16384)
        if not calls or any(c != expected for c in calls):
            raise ValueError("Unexpected model request")
        records[phase]["requests"] = len(calls)
        if phase == "coding":
            records[phase]["resumed_from"] = recovery_chain(dest, meta["group"], evidence)
    return records


def extract(name, row, stage, profile):
    task, group = row["task"], row["group"]
    src = original(name, task, group)
    folder = DEST / src.name
    talk = selected(folder, "clarify") if stage == "clarify" else src
    frozen = talk / "frozen.json"
    dialogue = read(talk / "dialogue.json")
    exchanges = [read(p) for p in sorted(talk.glob("exchange-?.json"))]
    if (len(exchanges) != dialogue["rounds"] or len(exchanges) > 3 or
            len(read(frozen)["evidence"]["messages"]) != 2 * len(exchanges)):
        raise ValueError("Invalid dialogue")
    if row.get("input") and sha(src / "inputs/input.json") != row["input"]:
        raise ValueError("Changed input")
    data = dict(task=task, group=group, batch=name, stage=stage, stop=dialogue["stop"],
                rounds=len(exchanges), question_chars=sum(len(x["question"]) for x in exchanges),
                reply_chars=sum(len(x["reply"]) for x in exchanges), recovery=activity(folder, stage, frozen))
    data.update(coding(src, folder, task, group, stage))
    data.update(understanding(src, folder, task, stage, profile))
    return data


def main(target, inspect=False):
    sys.path[:0] = [str(SOURCE), str(RELEASE / "harness")]
    profile = verify_environment()["judge"]["pi_profile"]
    planned = {(t, g): phase for _, t, g, phase in plan()}
    out = []
    skipped = 0
    for name in ("main", "direct", "static", "dev"):
        for row in read(DATA / f"refresh-{name}-066.json")["rows"]:
            stage = planned.get((row["task"], row["group"]))
            try:
                out.append(extract(name, row, stage, profile))
            except FileNotFoundError:
                if not inspect or not stage:
                    raise
                skipped += 1
    print("validated", len(out), "pending", skipped, "conflicts", sum(bool(r["conflicts"]) for r in out))
    if not inspect:
        save(target, out)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[1] == "inspect")
