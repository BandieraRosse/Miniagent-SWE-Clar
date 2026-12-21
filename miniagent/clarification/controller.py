"""Interview state contains only user-visible sources and short decision records."""

from .dynamic import DecisionReview
from .policy import candidates, select, text


def _source(row, answers):
    number, quote = row["reply"], text(row["quote"])
    if type(number) is not int or number < 1:
        raise ValueError("Invalid resolution source")
    matches = [i for i, answer in enumerate(answers, 1) if quote in answer]
    if number in matches:
        return dict(row, quote=quote)
    if len(matches) == 1:
        return dict(row, reply=matches[0], quote=quote, original_reply=number)
    raise ValueError("Resolution quote absent or ambiguous")


def _resolutions(rows, known, answers):
    if not isinstance(rows, list) or len(rows) > len(known):
        raise ValueError("Invalid resolved decisions")
    found = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "quote", "reply"}:
            raise ValueError("Missing resolution evidence")
        key = text(row["id"])
        if key not in known or key in found:
            raise ValueError("Unknown or duplicate resolution")
        found[key] = _source(row, answers)
    return found


class Interview:
    """One pending question at a time. Never spend a turn before an answer."""

    def __init__(self, limit, *, model_choice=False, workflow_first=False, dynamic=False):
        if type(limit) is not int or limit < 1:
            raise ValueError("Expected a positive question budget")
        if sum((model_choice, workflow_first, dynamic)) > 1:
            raise ValueError("Select only one clarification policy")
        self.review = DecisionReview() if dynamic else None
        self.limit = limit
        self.model_choice = model_choice
        self.workflow_first = workflow_first
        self.messages = []
        self.pending = None
        self.known = {}
        self.resolved = {}
        self.events = []
        self.stop = None

    @property
    def remaining(self):
        return self.limit - len(self.messages) // 2

    @property
    def state(self):
        data = {"known": dict(self.known), "resolved": dict(self.resolved)}
        if self.review and self.review.open:
            data["review"] = dict(self.review.open)
        return data

    def propose(self, plan):
        if self.stop or self.pending:
            raise ValueError("Interview is closed or awaiting an answer")
        items = candidates(plan)
        answers = [m["content"] for m in self.messages[1::2]]
        updates = _resolutions(plan["resolved"], self.known, answers)
        self.resolved.update(updates)
        asked = [m["content"] for m in self.messages[::2]]
        event = select(items, plan["preferred"], self.resolved, asked, model_choice=self.model_choice,
                       workflow_first=self.workflow_first)
        if self.review:
            self.review.update(items, event, self.resolved, self.remaining)
        self.events.append(event)
        self.known.update({k: v["scenario"] for k, v in items.items() if k not in self.resolved})
        if event["selected"] is None:
            self.stop = "filtered" if items else "ready"
        else:
            self.pending = items[event["selected"]]
        return self.pending

    def answer(self, reply):
        if not self.pending or self.stop:
            raise ValueError("No pending question")
        response = text(reply, 1_000_000)
        self.messages.extend([{"role": "candidate", "content": self.pending["question"]},
                              {"role": "client", "content": response}])
        self.pending = None
        if not self.remaining:
            self.stop = "budget"
