"""Read-only local progress and safe counters, no prompts, model messages or credentials."""

from collections import Counter
import sqlite3
import sys
from datetime import datetime
from prepare import ROOT, read, json


def session(folder):
    with sqlite3.connect("file:" + str(folder / "sessions.sqlite3") + "?mode=ro", uri=True) as conn:
        return json.loads(
            conn.execute(
                "select document_json from sessions where session_id=?",
                ((folder / "sid").read_text(encoding="utf-8"),),
            ).fetchone()[0]
        )


def main():
    phases, problems, attempts = Counter(), [], Counter()
    counts = Counter()
    for t in read(ROOT / "manifest.json")["tasks"]:
        folder = ROOT / t
        if not (folder / "progress.json").exists():
            phases["waiting"] += 1
            continue
        p = read(folder / "progress.json")
        phase = p["cursor"]
        if p["status"] == "failed" or p["error"]:
            problems.append((t, p["error"], p["retry"]))
        if (folder / "audit.json").exists():
            counts["audits"] += 1
        if (folder / "metrics.json").exists():
            counts["acceptances"] += 1
            phase = "grading"
        vs = list((folder / "grading").glob("RU-???.json"))
        counts["verdicts"] += len(vs)
        counts["conflicts"] += sum(read(x)["verdict"]["reference_conflict"] for x in vs)
        if (folder / "grading/summary.json").exists():
            phase = "scored"
        phases[phase] += 1
        attempts["retries"] += p["retry"]
        if t[-3:] in sys.argv or "all" in sys.argv:
            c = session(folder)
            print(
                t,
                c["status"],
                c["cursor"],
                c["budget"]["dialogue_rounds_used"],
                [(i["role"], len(i["content"])) for i in c["dialogue"]["messages"]],
                [e.get("code") for e in c.get("errors", [])][-3:],
                p["seconds"],
            )
    print(datetime.now().isoformat(timespec="seconds"), dict(phases), dict(counts), dict(attempts), problems)


if __name__ == "__main__":
    main()
