"""Prepare blinded RU requests. Only --score contacts the configured judge."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def save_once(path, value):
    if path.exists():
        if digest(read(path)) != digest(value):
            raise ValueError(f"Refusing to change frozen {path.name}")
        return
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def requests(task, answer):
    from runtime.audit import build_semantic_judge_payload, validate_audit_output
    from runtime.registry import load_registry

    registry = load_registry(task)
    parsed = validate_audit_output(answer, registry)
    pairs = build_semantic_judge_payload(parsed, registry)["items"]
    answers = [{key: row[key] for key in ("ru_id", "audit_question", "candidate_status", "candidate_answer")}
               for row in pairs]
    tests = (task / "evaluation/tests").resolve(strict=True)
    if not tests.is_relative_to(task):
        raise ValueError("Test directory outside task")
    for unit, row in zip(registry.slots, pairs, strict=True):
        sources = {}
        for ref in unit.tests:
            path = (task / ref.file).resolve(strict=True)
            if not path.is_relative_to(tests):
                raise ValueError("Unexpected test source")
            sources[ref.file] = path.read_text(encoding="utf-8")
        yield {"target_ru_id": unit.slot_id, "target_question": unit.audit_question,
               "requirement": unit.content, "reference_answer": row["reference_answer"],
               "candidate_answers": answers, "test_sources": sources}


def collect(folder, inputs, model, prompt):
    scores = {}
    for request in inputs:
        ru = request["target_ru_id"]
        record = read(folder / (ru + ".json"))
        if (record["model"] != model or record["prompt"] != prompt or
                digest(record["request"]) != digest(request)):
            raise ValueError("Stale judge inputs")
        verdict = record["verdict"]
        labels = {"correct": 1, "partial": 0.5, "incorrect": 0}
        if (not record["complete"] or verdict["reference_conflict"] is not False or
                verdict["ru_id"] != ru or ru in scores or verdict["label"] not in labels or
                type(verdict["score"]) not in (int, float) or verdict["score"] != labels[verdict["label"]]):
            raise ValueError(f"Conflict or incomplete judgment for {ru}")
        scores[ru] = verdict["score"]
    if not scores:
        raise ValueError("Empty answer set")
    return {"scores": scores, "cs": sum(scores.values()) / len(scores)}


def grade(release, run, config, score):
    import re

    task = read(run / "protocol.json")["task"]
    audit = read(run / "audit.json")
    if not re.fullmatch(r"SWECLAR-[0-9]{3}", task) or audit["task"] != task:
        raise ValueError("Mismatched task")
    profile = read(config)["judge"]["pi_profile"]
    if not profile["base_url"].startswith("https://") or profile["api"] != "openai-completions":
        raise ValueError("Expected a trusted HTTPS Chat Completions judge")
    model = profile["model"]
    folder = run / "grading"
    folder.mkdir(mode=0o700, exist_ok=True)
    inputs = list(requests(release / "SWE-Clar/tasks" / task, audit["answer"]))
    helper = release / "audit/grade_saved_answer.py"
    prompt = (release / "audit/understanding_judge.txt").read_text(encoding="utf-8")
    save_once(folder / "manifest.json", {"task": task, "inputs": digest(inputs), "prompt": digest(prompt),
              "helper": hashlib.sha256(helper.read_bytes()).hexdigest(), "profile": digest(profile)})
    for request in inputs:
        ru = request["target_ru_id"]
        source, dest = folder / f"{ru}.input.json", folder / f"{ru}.json"
        save_once(source, request)
        if score and not dest.exists():
            print(task, ru, "grading", flush=True)
            subprocess.run([sys.executable, str(helper), "--input", str(source), "--output", str(dest),
                            "--model", model, "--base-url", profile["base_url"],
                            "--key-env", profile["api_key_env"]], check=True, timeout=420)
    if score:
        result = collect(folder, inputs, model, prompt)
        save_once(folder / "summary.json", dict(task=task, **result))
        print(task, "CS", result["cs"])
    else:
        print(task, len(inputs), "blinded requests prepared offline")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--score", action="store_true", help="Send the saved answers to the configured judge")
    args = parser.parse_args()
    grade(args.release.resolve(), args.run.resolve(), args.config, args.score)
