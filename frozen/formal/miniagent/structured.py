"""Read a single JSON final reply in a read-only phase, with one format correction."""

import json
import re


CORRECTION = """The last response did not match the required JSON format or field constraints.
Return only one corrected JSON object using the exact schema in the original instructions.
Preserve all decisions and evidence. Do not invent missing facts, reconsider the task, call
tools, or add commentary. Use exact supporting quotes and null for unknown answer values."""


class InvalidReply(ValueError):
    """The one permitted correction failed validation."""


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON fields")
    return result


def parse_object(raw):
    content = raw.strip()
    if match := re.fullmatch(r"```(?:json)?\s*\n(.*)\n```", content, re.IGNORECASE | re.DOTALL):
        content = match.group(1)
    value = json.loads(content, object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ValueError("Expected one JSON object")
    return value


def checked_reply(agent, validate):
    """Validate without mutating the interview. Never retry a valid answer."""
    def read():
        value = parse_object(agent.session.messages[-1]["content"])
        validate(value)
        return value

    try:
        return read(), False
    except ValueError:
        pass
    limit = agent.max_rounds
    try:
        agent.max_rounds = 1
        if not agent.run(CORRECTION, interactive=False):
            raise InvalidReply("Structured reply correction did not finish")
        try:
            return read(), True
        except ValueError as error:
            raise InvalidReply("Invalid structured reply after correction") from error
    finally:
        agent.max_rounds = limit
