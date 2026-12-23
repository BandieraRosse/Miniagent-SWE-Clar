"""Verify Pi candidate settings, paired inputs and full grade provenance, export only non-sensitive counters."""

from collections import Counter
from datetime import datetime
from pathlib import Path
import sys
import json

from watch import session
from prepare import H, SRC, ROOT, read, sha, SNAP, config, CAT

sys.path[:0] = [str(H), str(SNAP)]
from experiments.sweclar.grade import requests, digest


def verify_grading(task, inputs):
    folder = ROOT / task / "grading"
    rubric = (SRC / "audit/understanding_judge.txt").read_text(encoding="utf-8")
    assert read(folder / "manifest.json") == {
        "task": task,
        "inputs": digest(inputs),
        "helper": sha(SRC / "audit/grade_saved_answer.py"),
        "prompt": digest(rubric),
        "profile": digest(config()["judge"]["pi_profile"]),
    }
    assert len(set(q["target_ru_id"] for q in inputs)) == len(inputs)
    for req in inputs:
        u = req["target_ru_id"]
        path = folder / (u + ".input.json")
        if path.exists():
            assert read(path) == req
        if (folder / (u + ".json")).exists():
            assert path.exists()


def numeric(path, request):
    d = read(path)
    assert d["request"] == request and d["model"] == "gpt-5.6-luna"
    assert d["prompt"] == (SRC / "audit/understanding_judge.txt").read_text(encoding="utf-8")
    v = d["verdict"]
    assert v["ru_id"] == request["target_ru_id"]
    assert d["complete"] == (not v["reference_conflict"])
    assert v["score"] == {"correct": 1, "partial": 0.5, "incorrect": 0}[v["label"]]
    return {"score": v["score"], "conflict": v["reference_conflict"]}


def stats(t, c):
    assert c["task_id"] == t and c["budget"]["dialogue_round_limit"] == 3
    d = c["dialogue"]
    a = [m for m in d["messages"] if m["role"] == "candidate"]
    qs = [len(m["content"]) for m in a if m["action"] == "message"]
    rs = [len(m["content"]) for m in d["messages"] if m["role"] == "client"]
    assert len(qs) <= 3 and all(0 < n <= 600 for n in qs)
    if c["frozen_context"]:
        assert len(qs) == len(rs) == c["budget"]["dialogue_rounds_used"]
        assert d["end_reason"] == ("ready" if len(qs) < 3 else "round_budget_exhausted")
    g1 = ROOT.parent / "refresh-main-066" / f"{t}-G1"
    assert (g1 / "inputs/prompt.md").read_bytes().decode() == c["job_context"]["public_task"]
    b = c["branches"]
    traces = [("clarify", m["model_trace"]) for m in a]
    if b.get("audit"):
        traces.append(("audit", b["audit"]["model_trace"]))
    if b.get("coding"):
        for x in b["coding"].get("actions", []):
            traces.append(("coding", x["model_trace"]))
    calls = Counter()
    events = Counter()
    for stage, tr in traces:
        assert tr["request_settings"]
        for r in tr["request_settings"]:
            assert r["api"] == "openai-completions" and r["model"] == "gpt-5.6-luna"
            assert r["thinking_level"] == "high" and r["reasoning_effort"] == "high"
            assert (r["max_tokens"] or r["max_completion_tokens"]) == 16384
            calls[stage] += 1
        allowed = {
            "clarify": {"read", "message_client", "finish_clarification"},
            "audit": {"read", "submit_audit_answers"},
            "coding": {"read", "write", "edit", "submit_delivery"},
        }[stage]
        assert set(tr["request"]["tool_permissions"]) == allowed
        for event in tr["tool_events"]:
            assert event["tool"] in allowed
            events[event["tool"]] += 1
    return dict(
        task=t,
        rounds=len(rs),
        stop=d["end_reason"],
        question_chars=sum(qs),
        reply_chars=sum(rs),
        max_message=max(qs, default=0),
        retries=sum(c["automatic_retries"].values()) if c.get("automatic_retries") else 0,
        calls=calls,
        tools=events,
        prompt_sha256=sha(g1 / "inputs/prompt.md"),
    )


def extract(t):
    p = ROOT / t
    c = session(p)
    row = stats(t, c)
    assert c["status"] == "succeeded" and c["cursor"] == "completed"
    a, b = c["branches"]["audit"], c["branches"]["coding"]
    assert not b["audit_output_included"] and a["base_prefix_digest"] == b["base_prefix_digest"]
    assert c["branch_point"]["audit_and_coding_share_frozen_input"]
    assert not c["branch_point"]["audit_output_included_in_coding"]
    assert read(p / "audit.json") == {"task": t, "answer": a["output"]}
    assert b["metrics"] == read(p / "metrics.json") and not b["metrics"]["evaluation_incomplete"]
    assert all(row["calls"][k] > 0 for k in ["clarify", "audit", "coding"])
    units = {}
    inputs = list(requests(SRC / "SWE-Clar/tasks" / t, a["output"]))
    verify_grading(t, inputs)
    for req in inputs:
        uid = req["target_ru_id"]
        v = numeric(p / "grading" / (uid + ".json"), req)
        votes = []
        if v["conflict"]:
            assert read(p / "repeat" / uid / "input.json") == req
            for n in range(1, 4):
                slot = p / "repeat" / uid / f"{n}.json"
                if slot.exists():
                    votes.append(numeric(slot, req))
        result = b["metrics"]["per_slot_results"][uid]
        assert not result["missing_or_skipped"]
        units[uid] = dict(**v, votes=votes, passed=result["passed"])
    assert set(units) == set(b["metrics"]["per_slot_results"])
    elapsed = (
        datetime.fromisoformat(c["completed_at"]) - datetime.fromisoformat(c["created_at"])
    ).total_seconds()
    return dict(**row, units=units, resolved=b["metrics"]["resolved"], execution_seconds=round(elapsed, 2))


if __name__ == "__main__":
    m = read(ROOT / "manifest.json")
    assert all(sha(H / f) == h for f, h in m["files"].items()) and sha(CAT) == m["catalog"]
    tasks = m["tasks"]
    if sys.argv[1:] == ["manifests"]:
        for t in tasks:
            answer = read(ROOT / t / "audit.json")["answer"]
            verify_grading(t, list(requests(SRC / "SWE-Clar/tasks" / t, answer)))
        print(len(tasks), "frozen answer sets and grade manifests verified")
    elif sys.argv[1:] and sys.argv[1] == "finished":
        available = [t for t in tasks if (ROOT / t / "grading/summary.json").exists()]
        data = [extract(t) for t in available]
        print(len(data), "verified including CS, delivery, trace and frozen context")
    elif sys.argv[1:] and sys.argv[1] == "check":
        good = 0
        for task in tasks:
            if not (ROOT / task / "sid").exists():
                continue
            r = stats(task, session(ROOT / task))
            if task[-3:] in sys.argv:
                print(task, r["rounds"], r["stop"], dict(r["calls"]), dict(r["tools"]))
            good += 1
        print("checked", good)
    else:
        rows = [extract(t) for t in tasks]
        assert sum(len(r["units"]) for r in rows) == 249
        assert all(len(u["votes"]) == (3 if u["conflict"] else 0)
                   for r in rows for u in r["units"].values())
        out = Path(__file__).with_name("pi.json")
        out.write_text(json.dumps(dict(manifest=m, rows=rows), indent=2), encoding="utf-8")
        print(len(rows), "verified")
