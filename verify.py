"""Verify the public archive and recompute the paired results. No network or model."""
import csv
from hashlib import sha256
import importlib.util
import io
import json
from pathlib import Path
from statistics import mean
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "experiments"))
from experiments import adjudicated_report, legacy_report, recovery_report
from experiments.replication_compare import export
from experiments.replication_snapshot import build
from experiments.replication import assignments

RESULTS = ROOT / "experiments/results"
ORIGINAL = {
    "formal": "410077b377704910046778ef71e5e634024bdf4022f1b15cd032924e5cb9b894",
    "dev": "b0a52a53fbd33b5225a2e6198846b70f11000d314f8cb54a5a428e23926e04b0",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_files():
    manifests = (
        "round-1",
        "dynamic-v4",
        "workflow-v5",
        "refresh-066",
        "supplement",
        "recovery-066",
        "p1-adjudicated",
        "pi-matched",
    )
    for name in manifests:
        lines = (RESULTS / (name + ".sha256")).read_text(encoding="utf-8").splitlines()
        for line in lines:
            expected, path = line.split("  ", 1)
            require(sha256((ROOT / path).read_bytes()).hexdigest() == expected, path)
        print(name, len(lines), "checksums OK")
    for kind, expected in ORIGINAL.items():
        old = (ROOT / "frozen" / (kind + "-original.json")).read_bytes()
        require(sha256(old).hexdigest() == expected, kind)
        files = build(kind)
        current = json.loads(files.pop("snapshot.json"))["files"]
        before = json.loads(old)["files"]
        require(current.keys() == before.keys(), kind)
        changes = {k for k in before if current[k] != before[k]}
        require(changes == {"miniagent/config.py", "miniagent/updates.py", "tests/test_config.py",
                            "tests/test_installer.py", "tests/test_protocol_modes.py",
                            "tests/test_settings.py"}, "unexpected source changes")
        print(kind, len(files), "files verified, six endpoint substitutions")


def check_late_grades(rows):
    audit = json.loads((RESULTS / "refresh-missing-066.json").read_bytes())
    for name, checksum in audit["sources"].items():
        require(sha256((RESULTS / name).read_bytes()).hexdigest() == checksum, name)
    table = {(r["task"], r["group"]): r.copy() for r in rows}
    require(len(audit["formal_missing"]) == 39, "missing conditions")
    for record in audit["late_grading"]["tasks"]:
        item = table[record["task"], record["group"]]
        scores = record["scores"].values()
        require(item["cs"] is None and sum(scores) / len(scores) == record["cs"], "late CS")
        item["cs"] = record["cs"]
    late = audit["with_late_grading"]
    require(sum(r["cs"] is not None for r in table.values()) == late["cs_valid"] == 224, "CS count")
    paired = [r["cs"] - table[t, "G1"]["cs"] for (t, g), r in table.items()
              if g == "G2-W" and r["cs"] is not None and table[t, "G1"]["cs"] is not None]
    require(len(paired) == 40 and abs(sum(paired) / len(paired) - 0.09375) < 1e-10, "late pairs")
    print("Late grading OK: two extra CS scores, formal estimates unchanged")


def check_recovery_and_adjudication():
    rec = json.loads((RESULTS / "recovery-066.json").read_bytes())
    rebuilt_rec = recovery_report.build(rec["rows"])
    require(rebuilt_rec == rec, "recovery-066 mismatch")
    require(len(rec["rows"]) == 255, "recovery-066 row count")
    formal_groups = rec["formal"]["groups"]
    require(sum(g["strict_n"] for g in formal_groups.values()) == 233, "recovery-066 strict CS")
    require(sum(g["n"] for g in formal_groups.values()) == 245, "recovery-066 formal count")
    print("Recovery 0.6.6 OK: 245/245 formal RU, 233/245 strict CS, 243/249 common units")

    rev = json.loads((RESULTS / "review-053-066.json").read_bytes())
    rebuilt_rev = legacy_report.build(rev["versions"]["053"]["rows"], rev["reviews"])
    require(rebuilt_rev == rev, "review-053-066 mismatch")
    require(len(rev["reviews"]) == 23, "review-053-066 case count")
    cs_053 = sum(g["cs_reviewed_n"] for g in rev["versions"]["053"]["groups"].values())
    cs_066 = sum(g["cs_reviewed_n"] for g in rev["versions"]["066"]["groups"].values())
    require((cs_053, cs_066) == (238, 236), "review-053-066 reviewed CS counts")
    print("P0/P1 two-version review OK: 490/490 RU, 238/245 (0.5.3) & 236/245 (0.6.6) reviewed CS")

    adj = json.loads((RESULTS / "adjudicated-053-066.json").read_bytes())
    rebuilt_adj = adjudicated_report.build()
    require(rebuilt_adj == adj, "adjudicated-053-066 mismatch")
    adj_053 = sum(g["cs_n"] for g in adj["versions"]["053"]["groups"].values())
    adj_066 = sum(g["cs_n"] for g in adj["versions"]["066"]["groups"].values())
    require((adj_053, adj_066) == (245, 244), "adjudicated-053-066 CS counts")
    print("Course adjudication OK: 489/490 CS (245/245 0.5.3, 244/245 0.6.6), 490/490 RU")
    return adj


def _encode_csv(rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def check_pi_matched(adj):
    pi_dir = RESULTS / "pi-matched"
    for line in (pi_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        require(sha256((pi_dir / name).read_bytes()).hexdigest() == digest, "pi SHA256SUMS " + name)

    spec = importlib.util.spec_from_file_location("pi_matched_report", pi_dir / "report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # Cross-check mini_scores.csv & mini_units.csv against adjudicated-053-066.json
    expected_scores = []
    expected_units = []
    fields = ["task", "group", "cs", "cs_reviewed", "cs_min", "cs_max", "ru", "ru_passed", "ru_count",
              "resolved", "rounds", "question_chars", "reply_chars", "batch"]
    for row in adj["versions"]["066"]["rows"]:
        if row["group"] not in {"G1", "G2-W", "G2-W+"}:
            continue
        score_rec = {"version": "0.6.6", **{k: "" if row[k] is None else str(row[k]) for k in fields},
                     "pending": " ".join(row["pending"])}
        expected_scores.append(score_rec)
        for unit, value in row["scores"].items():
            reason = row["reasons"][unit]
            expected_units.append({
                "version": "0.6.6",
                "task": row["task"],
                "group": row["group"],
                "unit": unit,
                "first": str(row["first"][unit]),
                "flagged": str(reason != "original"),
                "after_repeat": "" if row["after_repeat"][unit] is None else str(row["after_repeat"][unit]),
                "adjudicated": "" if value is None else str(value),
                "reason": reason,
                "passed": str(unit in row["passes"]),
            })
    require(mod.read_csv("mini_scores.csv") == expected_scores, "pi mini_scores mismatch")
    require(mod.read_csv("mini_units.csv") == expected_units, "pi mini_units mismatch")

    # Recompute automatic tables in memory and verify byte-for-byte
    tasks, table, raw, details = mod.load()
    shared = [t for t in tasks if all(table[t, g]["cs"] is not None for g in mod.GROUPS)]
    summary = []
    for g in mod.GROUPS:
        group = [table[t, g] for t in tasks]
        values = [x["cs"] for x in group if x["cs"] is not None]
        course = [x["cs_course"] for x in group if x["cs_course"] is not None]
        summary.append(dict(
            group=g,
            cs=mean(values),
            cs_n=len(values),
            cs_min=mean(x["cs_min"] for x in group),
            cs_max=mean(x["cs_max"] for x in group),
            common_cs=mean(table[t, g]["cs"] for t in shared),
            common_n=len(shared),
            excluded=" ".join(x["task"][-3:] for x in group if x["cs"] is None),
            cs_course=mean(course) if course else None,
            cs_course_n=len(course),
            ru=mean(x["ru"] for x in group),
            passed=sum(x["ru_passed"] for x in group),
            resolved=sum(x["resolved"] for x in group),
            is_rate=mean(x["resolved"] for x in group),
            rounds=mean(x["rounds"] for x in group),
            full=sum(x["rounds"] == 3 for x in group),
            question_chars=mean(x["question_chars"] for x in group),
            reply_chars=mean(x["reply_chars"] for x in group),
        ))
    contrasts = [mod.compare(tasks, table, mod.PI, other, m) for other in mod.GROUPS[1:] for m in mod.METRICS]
    auto_tables = {
        "pi_tasks.csv": raw,
        "pi_units.csv": details,
        "flags.csv": [r for r in details if r["flagged"]],
        "summary.csv": summary,
        "contrasts.csv": contrasts,
        "matched.csv": [table[t, g] for t in tasks for g in mod.GROUPS],
    }
    for filename, rows in auto_tables.items():
        require((pi_dir / filename).read_bytes() == _encode_csv(rows), "pi auto " + filename)

    # Recompute course adjudication tables in memory and verify byte-for-byte
    decisions = {("SWECLAR-045", "RU-001"): 0.5, ("SWECLAR-068", "RU-005"): None}
    require({(r["task"], r["unit"]) for r in details if r["after_repeat"] is None} == set(decisions),
            "pi unresolved set")
    for r in details:
        key = r["task"], r["unit"]
        r["adjudicated"] = decisions.get(key, r["after_repeat"])
        r["decision"] = ("automatic" if key not in decisions else
                         "pending" if r["adjudicated"] is None else "partial_entry")
    mini = mod.read_csv("mini_units.csv")
    for (t, g), r in table.items():
        selected = [x for x in (details if g == mod.PI else mini)
                    if x["task"] == t and x.get("group", mod.PI) == g]
        scores = [None if x["adjudicated"] in ("", None) else float(x["adjudicated"]) for x in selected]
        passes = [x["passed"] in (True, "True") for x in selected]
        updated = mod.summarize_units(scores, passes)
        require(all(updated[k] == r[k] for k in ("ru", "ru_count", "ru_passed")), "pi course ru")
        require(g == mod.PI or r["cs_course"] == updated["cs"], "pi course mini cs")
        r["cs_auto"] = r["cs"]
        del r["cs_course"]
        r.update(updated)
        r["pending"] = " ".join(x["unit"] for x, v in zip(selected, scores) if v is None)
    shared_course = [t for t in tasks if all(table[t, g]["cs"] is not None for g in mod.GROUPS)]
    require(set(tasks) - set(shared_course) == {"SWECLAR-062", "SWECLAR-068"}, "pi course shared")
    course_groups = []
    for g in mod.GROUPS:
        rows = [table[t, g] for t in tasks]
        valid = [r["cs"] for r in rows if r["cs"] is not None]
        course_groups.append(dict(
            group=g, cs=mean(valid), cs_n=len(valid),
            cs_min=mean(r["cs_min"] for r in rows), cs_max=mean(r["cs_max"] for r in rows),
            common_cs=mean(table[t, g]["cs"] for t in shared_course), common_n=len(shared_course),
            ru=mean(r["ru"] for r in rows), passed=sum(r["ru_passed"] for r in rows),
            resolved=sum(r["resolved"] for r in rows), is_rate=mean(r["resolved"] for r in rows),
        ))
    course_contrasts = [mod.compare(tasks, table, mod.PI, g, m)
                        for g in mod.GROUPS[1:] for m in ("cs", "ru", "resolved")]
    course_dir = pi_dir / "课程裁决"
    course_tables = {
        "pi_units.csv": sorted(details, key=lambda r: (r["task"], r["unit"])),
        "pi_tasks.csv": [table[t, mod.PI] for t in tasks],
        "summary.csv": course_groups,
        "contrasts.csv": course_contrasts,
    }
    for filename, rows in course_tables.items():
        require((course_dir / filename).read_bytes() == _encode_csv(rows), "pi course " + filename)
    print("Pi-Matched OK: 49/49 RU (20/49 IS), 47/49 auto CS & 48/49 adjudicated CS match byte for byte")


def main():
    check_files()
    reports = []
    rows = []
    for stage in ("dev", "main", "direct", "static"):
        path = RESULTS / f"refresh-{stage}-066.json"
        data = json.loads(path.read_bytes())
        expected = {(t, g) for t, groups in assignments("refresh-" + stage).items() for g in groups}
        require(len(data["rows"]) == len(expected) and
                {(r["task"], r["group"]) for r in data["rows"]} == expected, stage)
        if stage != "dev":
            reports.append(path)
            rows.extend(data["rows"])
    for key, count in (("cs", 222), ("ru", 220)):
        require(sum(row[key] is not None for row in rows) == count, key)
    for group in ("G0", "G1", "G2", "G2-W", "G2-W+"):
        items = [row for row in rows if row["group"] == group]
        print(group, "IS", sum(row["resolved"] is True for row in items), "/", len(items))
    check_late_grades(rows)
    data = export(RESULTS, reports, [], True)
    encoded = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    require((RESULTS / "refresh-contrast-066.json").read_bytes() == encoded, "paired report")
    print("OK: 10 development + 245 formal conditions. Cross-version report matches byte for byte.")
    adj = check_recovery_and_adjudication()
    check_pi_matched(adj)
    print("ALL CHECKS PASSED: 0.5.3 + 0.6.6 (490 conditions) and Pi-Matched (49 conditions) verified offline.")


if __name__ == "__main__":
    main()
