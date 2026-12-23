"""Offline analysis of Pi-Matched versus MiniAgent 0.6.6, no API calls."""

from collections import Counter
import csv
import json
from math import comb, isclose
from pathlib import Path
from random import Random
from statistics import mean

HERE = Path(__file__).resolve().parent
PI = "Pi-Matched"
GROUPS = [PI, "G1", "G2-W", "G2-W+"]
METRICS = ["cs", "ru", "resolved"]
SEED = 20261222


def write_csv(name, rows):
    with (HERE / name).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read_csv(name):
    with (HERE / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def review(record):
    votes = record["votes"]
    if not record["conflict"]:
        assert not votes
        return record["score"]
    assert len(votes) == 3
    valid = Counter(v["score"] for v in votes if not v["conflict"])
    return next((score for score, count in valid.items() if count >= 2), None)


def summarize_units(units, passed):
    n = len(units)
    assert n and len(passed) == n
    assert set(units) <= {None, 0, 0.5, 1} and all(type(b) is bool for b in passed)
    return dict(
        cs=mean(units) if None not in units else None,
        cs_min=mean(x if x is not None else 0 for x in units),
        cs_max=mean(x if x is not None else 1 for x in units),
        ru=mean(passed),
        ru_passed=sum(passed),
        ru_count=n,
    )


def load():
    source = json.loads((HERE / "pi.json").read_text(encoding="utf-8"))
    tasks = sorted(source["manifest"]["tasks"])
    assert len(tasks) == len(set(tasks)) == 49
    table, raw, details = {}, [], []
    assert sorted(r["task"] for r in source["rows"]) == tasks
    for r in source["rows"]:
        t = r["task"]
        scores, passes = [], []
        for uid, record in sorted(r["units"].items()):
            val = review(record)
            scores.append(val)
            passes.append(record["passed"])
            details.append(
                dict(
                    task=t,
                    unit=uid,
                    first=record["score"],
                    flagged=record["conflict"],
                    repeat=" ".join("?" if x["conflict"] else str(x["score"]) for x in record["votes"]),
                    after_repeat=val,
                    passed=record["passed"],
                )
            )
        assert 0 <= r["rounds"] <= 3 and 0 <= r["max_message"] <= 600
        assert r["tools"].get("bash", 0) == 0
        assert not r["resolved"] or all(passes)
        data = summarize_units(scores, passes)
        attrs = {k: r[k] for k in ("task", "rounds", "question_chars", "reply_chars", "resolved")}
        table[t, PI] = dict(group=PI, **attrs, **data, cs_course=None)
        raw.append(
            dict(
                **attrs,
                **data,
                stop=r["stop"],
                max_message=r["max_message"],
                requests=sum(r["calls"].values()),
                retries=r["retries"],
                seconds=r["execution_seconds"],
            )
        )
    assert len(details) == 249
    units = read_csv("mini_units.csv")
    assert len(units) == 747
    for r in read_csv("mini_scores.csv"):
        t, g = r["task"], r["group"]
        assert g in GROUPS[1:] and t in tasks and (t, g) not in table
        uu = [x for x in units if x["task"] == t and x["group"] == g]
        assert sorted(x["unit"] for x in uu) == sorted(x["unit"] for x in details if x["task"] == t)
        assert all(x["passed"] in ("True", "False") for x in uu)
        data = summarize_units(
            [float(x["after_repeat"]) if x["after_repeat"] else None for x in uu],
            [x["passed"] == "True" for x in uu],
        )
        assert isclose(data["ru"], float(r["ru"])) and data["ru_count"] == int(r["ru_count"])
        assert (data["cs"] is None and not r["cs_reviewed"]) or isclose(data["cs"], float(r["cs_reviewed"]))
        table[t, g] = dict(
            group=g,
            task=t,
            **data,
            cs_course=float(r["cs"]) if r["cs"] else None,
            resolved=r["resolved"] == "True",
            rounds=int(r["rounds"]),
            question_chars=int(r["question_chars"]),
            reply_chars=int(r["reply_chars"]),
        )
    assert len(table) == 196
    return tasks, table, raw, details


def compare(tasks, table, left, right, metric):
    pairs = [(table[t, left][metric], table[t, right][metric]) for t in tasks]
    both = [(a, b) for a, b in pairs if a is not None and b is not None]
    delta = [a - b for a, b in both]
    n = len(delta)
    rng = Random(SEED)
    samples = sorted(sum(rng.choices(delta, k=n)) / n for _ in range(10000))
    wins, losses = sum(x > 0 for x in delta), sum(x < 0 for x in delta)
    discordant = wins + losses
    p = None
    if metric == "resolved":
        p = min(1, 2 * sum(comb(discordant, k) for k in range(min(wins, losses) + 1)) / 2**discordant)
    bounds = [None, None]
    if metric == "cs":
        bounds = [
            mean(table[t, left][lo] - table[t, right][hi] for t in tasks)
            for lo, hi in [("cs_min", "cs_max"), ("cs_max", "cs_min")]
        ]
    return dict(
        left=left,
        right=right,
        metric=metric,
        n=n,
        left_mean=mean(a for a, b in both),
        right_mean=mean(b for a, b in both),
        delta=mean(delta),
        lo=samples[249],
        hi=samples[9749],
        win=wins,
        tie=n - discordant,
        loss=losses,
        mcnemar_p=p,
        min_delta=bounds[0],
        max_delta=bounds[1],
    )


def calculate():
    tasks, table, raw, details = load()
    shared = [t for t in tasks if all(table[t, g]["cs"] is not None for g in GROUPS)]
    summary = []
    for g in GROUPS:
        group = [table[t, g] for t in tasks]
        values = [x["cs"] for x in group if x["cs"] is not None]
        course = [x["cs_course"] for x in group if x["cs_course"] is not None]
        summary.append(
            dict(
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
            )
        )
    contrasts = [compare(tasks, table, PI, other, m) for other in GROUPS[1:] for m in METRICS]
    write_csv("pi_tasks.csv", raw)
    write_csv("pi_units.csv", details)
    write_csv("flags.csv", [r for r in details if r["flagged"]])
    write_csv("summary.csv", summary)
    write_csv("contrasts.csv", contrasts)
    write_csv("matched.csv", [table[t, g] for t in tasks for g in GROUPS])
    for r in summary:
        print(r["group"], "CS", f"{r['cs']:.2%}", r["cs_n"], "RU", f"{r['ru']:.2%}", "IS", r["resolved"])
        print("  common", r["common_n"], f"{r['common_cs']:.2%}", "bounds",
              f"{r['cs_min']:.2%}", f"{r['cs_max']:.2%}", "excluded", r["excluded"])
    for r in contrasts:
        print(
            r["left"],
            "-",
            r["right"],
            r["metric"],
            r["n"],
            *(f"{r[k] * 100:+.2f}" for k in ("delta", "lo", "hi")),
            r["win"],
            r["tie"],
            r["loss"],
        )
    return tasks, table, summary, contrasts


if __name__ == "__main__":
    calculate()
