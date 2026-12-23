"""Reproduce the approved course decisions without changing the automatic results."""
from collections import Counter
from hashlib import sha256
from statistics import mean

from report import HERE, GROUPS, PI, compare, load, read_csv, summarize_units, write_csv

OUT = HERE / "课程裁决"
DECISIONS = {("SWECLAR-045", "RU-001"): 0.5, ("SWECLAR-068", "RU-005"): None}


def main():
    for line in (HERE / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        assert sha256((HERE / name).read_bytes()).hexdigest() == digest, name
    tasks, table, _, units = load()
    assert {(r["task"], r["unit"]) for r in units if r["after_repeat"] is None} == set(DECISIONS)
    for r in units:
        key = r["task"], r["unit"]
        r["adjudicated"] = DECISIONS.get(key, r["after_repeat"])
        r["decision"] = ("automatic" if key not in DECISIONS else
                         "pending" if r["adjudicated"] is None else "partial_entry")
    mini = read_csv("mini_units.csv")
    for (t, g), r in table.items():
        selected = [x for x in (units if g == PI else mini)
                    if x["task"] == t and x.get("group", PI) == g]
        scores = [None if x["adjudicated"] in ("", None) else float(x["adjudicated"]) for x in selected]
        passes = [x["passed"] in (True, "True") for x in selected]
        updated = summarize_units(scores, passes)
        assert all(updated[k] == r[k] for k in ("ru", "ru_count", "ru_passed"))
        assert g == PI or r["cs_course"] == updated["cs"]
        r["cs_auto"] = r["cs"]
        del r["cs_course"]
        r.update(updated)
        r["pending"] = " ".join(x["unit"] for x, v in zip(selected, scores) if v is None)
    assert table["SWECLAR-045", PI]["cs"] == 0.6
    assert table["SWECLAR-068", PI]["cs"] is None
    shared = [t for t in tasks if all(table[t, g]["cs"] is not None for g in GROUPS)]
    assert set(tasks) - set(shared) == {"SWECLAR-062", "SWECLAR-068"}
    groups = []
    for g in GROUPS:
        rows = [table[t, g] for t in tasks]
        valid = [r["cs"] for r in rows if r["cs"] is not None]
        groups.append(dict(group=g, cs=mean(valid), cs_n=len(valid),
                           cs_min=mean(r["cs_min"] for r in rows), cs_max=mean(r["cs_max"] for r in rows),
                           common_cs=mean(table[t, g]["cs"] for t in shared), common_n=len(shared),
                           ru=mean(r["ru"] for r in rows), passed=sum(r["ru_passed"] for r in rows),
                           resolved=sum(r["resolved"] for r in rows), is_rate=mean(r["resolved"] for r in rows)))
    contrasts = [compare(tasks, table, PI, g, m) for g in GROUPS[1:] for m in ("cs", "ru", "resolved")]
    OUT.mkdir(exist_ok=True)
    write_csv(OUT / "pi_units.csv", sorted(units, key=lambda r: (r["task"], r["unit"])))
    write_csv(OUT / "pi_tasks.csv", [table[t, PI] for t in tasks])
    write_csv(OUT / "summary.csv", groups)
    write_csv(OUT / "contrasts.csv", contrasts)
    print(Counter(r["adjudicated"] for r in units))
    for row in groups + [x for x in contrasts if x["metric"] == "cs"]:
        print(row)


if __name__ == "__main__":
    main()
