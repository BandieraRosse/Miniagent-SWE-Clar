"""Validate observable decisions and select a question without calling a model."""

import re


IMPACT = ("risk", "core", "behavior", "minor")
FIELDS = {"id", "kind", "scenario", "evidence", "outcomes", "impact", "workflows", "cost", "question"}


def text(value, limit=600):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("Expected bounded nonempty clarification text")
    if any(ord(char) < 32 and char not in "\r\n\t" for char in value):
        raise ValueError("Control character in clarification")
    return value.strip()


def normalized(value):
    return " ".join(text(value).casefold().split()).rstrip("?.？。!！")


def _distinct(items, low, high):
    if not isinstance(items, list) or not low <= len(items) <= high:
        raise ValueError("Wrong number of clarification entries")
    labels = {normalized(item) for item in items}
    if len(labels) != len(items) or "" in labels:
        raise ValueError("Invalid or duplicate clarification entries")


def _check(item):
    if not isinstance(item, dict) or set(item) != FIELDS:
        raise ValueError("Invalid candidate fields")
    if not isinstance(item["id"], str) or not re.fullmatch(r"D[1-9][0-9]{0,4}", item["id"]):
        raise ValueError("Invalid decision ID")
    if item["impact"] not in IMPACT or item["cost"] not in ("short", "detailed"):
        raise ValueError("Invalid impact or cost")
    for key in ("scenario", "evidence", "question"):
        text(item[key])
    _distinct(item["workflows"], 1, 5)
    if item["kind"] == "choice":
        _distinct(item["outcomes"], 2, 3)
    elif item["kind"] != "missing" or item["outcomes"] != []:
        raise ValueError("Expected a choice or a missing agreement")


def candidates(plan):
    if not isinstance(plan, dict) or set(plan) != {"candidates", "preferred", "resolved"}:
        raise ValueError("Invalid clarification plan")
    items = plan["candidates"]
    if not isinstance(items, list) or len(items) > 3:
        raise ValueError("Expected at most three decisions")
    result = {}
    for item in items:
        _check(item)
        key = item["id"]
        if key in result:
            raise ValueError("Repeated decision ID")
        result[key] = item
    if result and (not isinstance(plan["preferred"], str) or plan["preferred"] not in result):
        raise ValueError("Invalid preferred decision")
    if not result and plan["preferred"] is not None:
        raise ValueError("Invalid preferred decision")
    return result


def priority(item):
    return (IMPACT.index(item["impact"]), -len(item["workflows"]),
            item["cost"] == "detailed", int(item["id"][1:]))


def workflow_priority(item):
    prerequisite = item["kind"] == "missing" and item["impact"] in ("core", "risk")
    return (not prerequisite, *priority(item))


def select(items, preferred, resolved, asked, *, model_choice=False, workflow_first=False):
    """Both policies apply the same exclusions. Only the ranking differs."""
    excluded = {}
    seen = {normalized(question) for question in asked}
    for key, item in items.items():
        question = normalized(item["question"])
        if key in resolved:
            excluded[key] = "resolved"
        elif item["impact"] == "minor":
            excluded[key] = "minor"
        elif not question or question in seen:
            excluded[key] = "duplicate"
        else:
            seen.add(question)
    eligible = [key for key in items if key not in excluded]
    rank = workflow_priority if workflow_first else priority
    ranked = min(eligible, key=lambda key: rank(items[key]), default=None)
    first = preferred if preferred in eligible else next(iter(eligible), None)
    return {"selected": first if model_choice else ranked, "ranked": ranked,
            "preferred": preferred, "excluded": excluded}
