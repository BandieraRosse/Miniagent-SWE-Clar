import json
from statistics import mean
import unittest
from report import compare, summarize_units, review, read_csv, GROUPS, HERE, PI, load


class ReportTests(unittest.TestCase):
    def test_review_requires_two_unflagged_matching(self):
        def judge(a, b, c):
            return review(
                dict(
                    score=1, conflict=True, votes=[dict(conflict=v is None, score=v or 0) for v in (a, b, c)]
                )
            )

        self.assertIsNone(judge(None, 0, None))
        self.assertIsNone(judge(None, 0, 1))
        self.assertEqual(judge(None, 0, 0), 0)
        self.assertEqual(judge(1, 0.5, 0.5), 0.5)

    def test_missing_is_not_zero(self):
        u = summarize_units([1, None, 0.5, 0], [False, True, True, True])
        self.assertIsNone(u["cs"])
        self.assertEqual((u["cs_min"], u["cs_max"], u["ru"]), (0.375, 0.625, 0.75))

    def test_pair(self):
        d = {}
        for i, (x, y) in enumerate([(0.5, 0), (None, 1), (1, 0.5)]):
            for key, v in [("a", x), ("b", y)]:
                d[i, key] = dict(cs=v, cs_min=v or 0, cs_max=v if v is not None else 1)
        p = compare([0, 1, 2], d, "a", "b", "cs")
        self.assertEqual((p["n"], p["delta"], p["lo"], p["hi"]), (2, 0.5, 0.5, 0.5))
        self.assertEqual((p["min_delta"], p["max_delta"]), (0, 1 / 3))

    def test_original_mini(self):
        r = read_csv("mini_scores.csv")
        for g, n, m in zip(GROUPS[1:], (6, 22, 18), (48, 47, 46)):
            data = [x for x in r if x["group"] == g]
            self.assertEqual(len(set(x["task"] for x in data)), 49)
            self.assertEqual(sum(int(x["ru_count"]) for x in data), 249)
            self.assertEqual(sum(x["resolved"] == "True" for x in data), n)
            self.assertEqual(sum(bool(x["cs_reviewed"]) for x in data), m)

    def test_exact(self):
        pairs = [(True, False)] * 5 + [(True, True)] * 44
        d = {(i, group): dict(resolved=v) for i, p in enumerate(pairs) for group, v in zip("ab", p)}
        p = compare(range(49), d, "a", "b", "resolved")
        self.assertEqual((p["win"], p["tie"], p["loss"], p["mcnemar_p"]), (5, 44, 0, 0.0625))

    def test_pi_frozen_results(self):
        tasks, table, rows, details = load()
        self.assertEqual(len(tasks), 49)
        self.assertEqual(len({(r["task"], r["unit"]) for r in details}), 249)
        self.assertEqual(sum(r["passed"] for r in details), 173)
        self.assertEqual(sum(r["resolved"] for r in rows), 20)
        self.assertEqual(sum(r["requests"] for r in rows), 580)
        self.assertAlmostEqual(mean(table[t, PI]["ru"] for t in tasks), 0.6931972789115647)
        for group, totals in zip(GROUPS[1:], [(14, 35, 0), (4, 39, 6), (8, 35, 6)]):
            pairs = [int(table[t, PI]["resolved"]) - int(table[t, group]["resolved"]) for t in tasks]
            self.assertEqual(tuple(pairs.count(x) for x in (1, 0, -1)), totals)

    def test_unresolved_votes_and_scores(self):
        tasks, table, _, _ = load()
        data = json.loads((HERE / "pi.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(r["task"] for r in data["rows"]), tasks)
        for row in data["rows"]:
            grades = []
            for unit in row["units"].values():
                self.assertEqual(len(unit["votes"]), 3 if unit["conflict"] else 0)
                marks = [v["score"] for v in unit["votes"] if not v["conflict"]]
                clean = next((s for s in (0, 0.5, 1) if marks.count(s) >= 2), None)
                grades.append(clean if unit["conflict"] else unit["score"])
            detail = table[row["task"], PI]
            self.assertEqual(detail["cs"], None if None in grades else mean(grades))
            self.assertAlmostEqual(detail["cs_max"] - detail["cs_min"], grades.count(None) / len(grades))

    def test_common_and_paired_integrity(self):
        tasks, table, _, _ = load()
        for group in GROUPS:
            for task in tasks:
                r = table[task, group]
                self.assertEqual(r["resolved"], r["ru_passed"] == r["ru_count"])
                self.assertEqual(r["cs"] is not None, r["cs_min"] == r["cs_max"])
                if r["cs"] is not None:
                    self.assertEqual(r["cs"], r["cs_min"])
        for group in GROUPS[1:]:
            shared = [t for t in tasks if None not in [table[t, g]["cs"] for g in (PI, group)]]
            measured = compare(tasks, table, PI, group, "cs")
            self.assertEqual(measured["n"], len(shared))
            self.assertEqual(measured["win"] + measured["tie"] + measured["loss"], len(shared))
            self.assertAlmostEqual(measured["delta"], mean(table[t, PI]["cs"] for t in shared)
                                   - mean(table[t, group]["cs"] for t in shared))


if __name__ == "__main__":
    unittest.main()
