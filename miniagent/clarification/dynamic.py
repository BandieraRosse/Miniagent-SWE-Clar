"""Revisit consequential decisions without sending stale drafts to the user."""

from .policy import priority


class DecisionReview:
    def __init__(self):
        self.open = {}
        self.asked = []

    def _order(self, item, remaining):
        # A deferred core question must still be a live core decision this turn.
        prior = self.open.get(item["id"])
        deferred = (item["impact"] == "core" and prior and prior["impact"] == "core"
                    and prior["status"] == "deferred")
        already_risk = "risk" in self.asked and "core" not in self.asked
        promote = deferred and (remaining == 1 or already_risk)
        return (not promote, prior["since"] if promote else 0, *priority(item))

    def update(self, items, event, resolved, remaining):
        for key in resolved:
            self.open.pop(key, None)
        legal = {key: item for key, item in items.items() if key not in event["excluded"]}
        event["static"] = event["ranked"]
        event["revisited"] = [key for key in legal if key in self.open]
        event["partial"] = [key for key in event["revisited"] if self.open[key]["status"] == "asked"]
        if not legal:
            return
        selected = min(legal.values(), key=lambda item: self._order(item, remaining))
        event["ranked"] = event["selected"] = selected["id"]
        for key, item in legal.items():
            prior = self.open.get(key, {})
            if key == selected["id"]:
                status = "asked"
            elif prior.get("status") in ("asked", "partial"):
                status = "partial"
            else:
                status = "deferred"
            self.open[key] = dict(status=status, since=prior.get("since", len(self.asked) + 1),
                                  impact=item["impact"], question=item["question"], evidence=item["evidence"])
        self.asked.append(selected["impact"])
