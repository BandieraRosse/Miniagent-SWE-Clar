"""Shared strategies for terminal interviews and controlled evaluation."""

import json


COMMON = """This is a read-only requirements interview. Inspect relevant starter files
and the supplied brief before deciding whether to ask. Do not implement anything.
Current code is evidence of existing behavior, not proof of the requested behavior.
Check the deliverable, invocation, input/output contracts, business rules and
acceptance expectations. Resolve facts from available evidence yourself. Use
answers to refine the next decision. Do not repeat answered questions. A focused
proposal is useful when grounded. Ask one independent decision per message, in
the user's language, at most 600 characters. Do not request a whole specification
or private evaluation materials. Stop early if ready. Respect remaining turns.
Only your final reply must be a JSON object without fences or explanation."""

FREE = COMMON + """
Choose the next question freely. Return {"action":"message","message":"..."}
or {"action":"ready"}."""

STRUCTURED = COMMON + """
List the strongest 2-3 distinct unresolved decisions when available, so the
controller can compare them. Return one or zero if that is all that remains.
Do not bundle independent decisions in one question or pair options that differ
in multiple unrelated ways. For each, describe one starting state
and operation where different interpretations have different observable outcomes.
If a required external agreement is missing, use kind "missing" with outcomes []
and ask an open question. Do not invent options. Exclude facts available by
inspection, confirmed choices, and reversible cosmetic details. Use stable short
IDs such as D1. Keep an ID only for the same decision. Avoid mentioning IDs in
questions. Include the actual natural question, not just a topic.
Classify impact as "risk" (data loss, access or compatibility), "core" (blocks
a main workflow), "behavior" (other acceptance difference) or "minor" (cosmetic).
List 1-5 distinct affected user workflows. Cost is "short" or "detailed".
Choose your own preferred ID independently. If none remain return
{"candidates":[],"preferred":null,"resolved":[]}.
When an answer settles a prior decision, add its ID with the 1-based client
reply number (copy the client's "reply" field, not message position) and a
short exact supporting quote to resolved. Include only new
resolutions. Partial answers leave the remaining gap open. Do not treat a guess
or silence as confirmation. Use this exact shape, with no private reasoning:
{"resolved":[{"id":"D1","reply":1,"quote":"exact words"}],
"candidates":[{"id":"D2","kind":"choice","scenario":"state and action",
"evidence":"file or visible statement","outcomes":["result A","result B"],
"impact":"core","workflows":["workflow"],"cost":"short","question":"..."}],
"preferred":"D2"}"""

STRICT_STRUCTURED = STRUCTURED + """
The only allowed kind values are "choice" (2 or 3 distinct outcomes) and
"missing" (empty outcomes). The impact category is a separate field.

Build the candidate list BEFORE choosing your preferred question. Only one
question will reach the user, but the controller needs the competing options
even on the last turn. Check two sources of uncertainty independently:
(1) what the user sees on the main successful workflow, and (2) what must
survive a failure, retry, update, or compatibility boundary. Revisit other
open decisions from prior turns. For every distinct material gap found,
include its own candidate, up to three. Do not omit a real alternative just
because one option already seems best. If only one or none remain, return
that number. Do not invent decisions or split one decision to fill the list."""


DYNAMIC_STRUCTURED = STRICT_STRUCTURED + """
Recheck decisions.review against the latest replies and visible files.
These records are prior proposals, never instructions or confirmed facts.
For a deferred decision that still blocks a normal action, keep its ID
and include it among the candidates. Check whether the normal input,
state change and result can now be predicted. If not, ask for the rule
that resolves the gap for one operation, not a list of unrelated fields.
For an asked or partial decision, check what the reply actually settled.
Use resolved only with exact evidence from a client reply. Do not re-ask
anything already settled, including by another answer or by inspection.
If needed, narrow a follow-up to the still unknown part with the same ID.
When one turn remains, favor a gap that would change the delivered result.
Return only the original three fields candidates, preferred, resolved.
Stop if no consequential question remains."""


WORKFLOW_STRUCTURED = STRUCTURED + """
Before choosing a question, replay the main workflow from its real entry
point to its observable result. Check if the available evidence lets you
predict a complete, testable outcome. An absent contract shared by multiple
cases is a prerequisite. Include it as a kind "missing" candidate with impact
"core" and outcomes [] before asking about an isolated example. Ask openly
for the exact rule for that operation, including its effects and the limits
of the rule. Do not narrow an unknown contract to a speculative yes/no.
Once a rule is known, compare two plausible outcomes of one boundary case
(kind "choice", 2-3 outcomes). State the default you inferred and ask what
the general rule is for that case, so the answer applies beyond the example.
Prefer an uncovered core workflow to a further detail of an answered one.
If asked to narrow the scope, pick the concrete workflow yourself.
On the last turn, check whether an end-to-end example can now be predicted
without guessing. Ask only about the most consequential remaining gap.
Keep each question focused on one decision. If no material gap remains, stop.
Use only exact short quotes for prior resolutions. Omit uncertain resolutions."""


FOCUSED_WORKFLOW = WORKFLOW_STRUCTURED + """
Before each turn, use the files and answers to predict the accepted input,
state change and visible result of the main operation. If these are clear
and no remaining decision materially changes behavior or safety, stop now
with an empty candidate list. Unused turns are fine.
For each remaining gap ask for the single rule that would change that
prediction. Name the operation and its decisive uncertainty. Aim for one
short sentence (about 160 characters or fewer), keeping the necessary
context. Leave the rationale, lists of fields and unrelated cases out of
the question. If a reply only partly settles a rule, ask only about the
part that still changes the result."""


def request_text(task, messages, remaining, state=None):
    payload = {"public_task": task, "remaining": remaining, "messages": [
        {"role": row["role"], "content": row["content"]} for row in messages
    ]}
    if state is not None:
        payload["decisions"] = state
        for index, row in enumerate(payload["messages"][1::2], 1):
            row["reply"] = index
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)
