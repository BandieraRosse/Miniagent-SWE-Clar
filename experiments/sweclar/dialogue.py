"""Collect approved conversation separately from private supervision and policy traces."""

import json
from copy import deepcopy
from time import monotonic

from miniagent.clarification.controller import Interview
from miniagent.clarification.policy import text
from miniagent.structured import InvalidReply


def _usage(attempt, role):
    trace = getattr(attempt, role + "_trace", None) or {}
    usage = trace.get("usage") or {}
    return {key: usage.get(key) for key in ("input_tokens", "output_tokens", "cache_read_tokens",
                                           "cache_write_tokens", "llm_calls")}


def _action(group, reply, interview):
    from runtime.actions import parse_candidate_action

    if group != "G1":
        selected = interview.propose(reply)
        if not selected:
            return None
        reply = {"action": "message", "message": selected["question"]}
    action = parse_candidate_action(json.dumps(reply))
    if action.action == "ready":
        interview.stop = "ready"
        return None
    if action.action != "message":
        raise ValueError("Expected one client-facing message")
    question = text(action.message)
    if group == "G1":
        interview.pending = {"question": question}
    return question


def clarify(group, public_task, ask, customer, limit, record, *, workflow_first=False):
    interview = Interview(limit, model_choice=group == "G2-P", workflow_first=workflow_first, dynamic=group == "G2-D")
    evidence = {"public_task": public_task, "messages": interview.messages}
    disclosed = set()
    if group == "G0":
        interview.stop = "direct"
    while not interview.stop:
        index = len(interview.messages) // 2 + 1
        context = dict(evidence, remaining=interview.remaining)
        if group != "G1":
            context["decisions"] = interview.state

        def validate(value):
            _action(group, value, deepcopy(interview))

        try:
            reply = ask(group, "clarify", context, f"question-{index}", validate)
        except InvalidReply:
            interview.stop = "invalid_format"
            break
        question = _action(group, reply, interview)
        if not question:
            break
        start = monotonic()
        response = customer.respond(
            public_task=public_task, candidate_message=question, approved_history=list(interview.messages),
            previously_disclosed_hidden_ru_ids=sorted(disclosed),
            current_client_message_id=f"client-{index}", current_candidate_message_id=f"candidate-{index}",
        )
        disclosed.update(response.newly_disclosed_hidden_ru_ids)
        interview.answer(response.text)
        attempts = getattr(response, "attempts", [])
        record(f"exchange-{index}", {"question": question, "reply": response.text,
               "seconds": monotonic() - start, "attempts": len(attempts),
               "usage": [{r: _usage(a, r) for r in ("client", "supervisor")} for a in attempts],
               "question_count": getattr(attempts[-1], "question_count", None) if attempts else None})
    record("dialogue", dict(stop=interview.stop, rounds=limit - interview.remaining,
                            events=interview.events, decisions=interview.state))
    return evidence
