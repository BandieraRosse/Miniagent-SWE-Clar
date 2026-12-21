"""Verify the public archive and recompute the paired results. No network or model."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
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
    for name in ("round-1", "dynamic-v4", "workflow-v5", "refresh-066", "supplement"):
        lines = (RESULTS / (name + ".sha256")).read_text(encoding="utf-8").splitlines()
        for line in lines:
            expected, path = line.split()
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


if __name__ == "__main__":
    main()
