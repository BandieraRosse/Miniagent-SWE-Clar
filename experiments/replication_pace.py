"""Bound candidate concurrency using transport failures and completed jobs per hour."""

from threading import Lock
from time import monotonic, time_ns

from .resume_workflow import interrupted
from .sweclar.batch import run_one
from .sweclar.grade import save_once


class ReplicationPace:
    """Only change future admissions. Never inspect answers, scores or test results."""

    def __init__(self, ceiling, warmup):
        if not 1 <= ceiling <= 28 or warmup < 0:
            raise ValueError("Invalid replication capacity")
        self.ceiling = ceiling
        self.warmup = warmup
        self.current = min(20, ceiling)
        self.lock = Lock()
        self.window = {}
        self.started = monotonic()
        self.samples = []
        self.baseline = None
        self.rejected = None

    def limit(self, elapsed):
        with self.lock:
            return min(16, self.current) if elapsed < self.warmup else self.current

    def _adjust(self, failures, completed, seconds):
        if failures >= 3:
            self.current = max(min(8, self.ceiling), self.current - 4)
            self.baseline, self.samples = None, []
            return "interruptions"
        self.samples.append((completed, seconds, failures))
        if len(self.samples) < 2:
            return "observe"
        rate = 3600 * sum(n for n, _, _ in self.samples) / sum(t for _, t, _ in self.samples)
        stable = all(count <= 1 for _, _, count in self.samples)
        self.samples = []
        if self.baseline is not None and rate <= self.baseline:
            self.rejected = self.current
            self.current -= 4
            self.baseline = None
            return "no_gain"
        self.baseline = None
        if stable and completed and self.current + 4 <= self.ceiling and self.current + 4 != self.rejected:
            if self.current >= 20:
                self.baseline = rate
            self.current += 4
            return "increase"
        return "hold"

    def record(self, output, name, failure, complete):
        with self.lock:
            self.window[name] = (failure, complete)
            if len(self.window) < 12:
                return
            now = monotonic()
            seconds = max(0.001, now - self.started)
            self.started = now
            errors = {key: v[0] for key, v in self.window.items()}
            completed = sum(v[1] for v in self.window.values())
            previous = self.current
            reason = self._adjust(sum(errors.values()), completed, seconds)
            save_once(output / f"pace-{time_ns()}.json",
                      dict(previous=previous, workers=self.current, interrupted=errors,
                           completed=completed, seconds=seconds, reason=reason))
            print("capacity", self.current, reason, "interruptions", sum(errors.values()),
                  "complete", completed, flush=True)
            self.window = {}

    def __call__(self, args, task, group):
        complete = run_one(args, task, group)
        folder = args.output / f"{task}-{group}"
        self.record(args.output, folder.name, interrupted(folder), complete)
        return complete
