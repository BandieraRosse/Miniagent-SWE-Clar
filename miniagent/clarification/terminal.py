"""Run a temporary, file-only planning turn before the normal user task."""

import json
from copy import deepcopy

from ..budget import add_usage
from ..core import Agent
from ..processes import ProcessManager
from ..sessions import Session
from ..structured import checked_reply
from ..tools.strict import StrictToolRegistry
from .controller import Interview
from .prompts import DYNAMIC_STRUCTURED, STRICT_STRUCTURED, request_text


def _history(app):
    visible = [m for m in app.session.active_messages() if m["role"] in ("user", "assistant")
               and m.get("content") and not m.get("tool_calls")]
    return [{"role": m["role"], "content": m["content"][:4000]} for m in visible[-8:]]


def _plan(app, prompt, interview):
    from ..web import BrowserUI

    ui = BrowserUI("read-only")
    ui.redact = app.redact
    session = Session(app.workspace, app.config.provider, app.config.model, save=False, redact=app.redact)
    manager = ProcessManager(app.workspace, ui.approve, app.redact)
    try:
        tools = StrictToolRegistry(app.workspace, manager, ui.approve, app.redact, lambda: "read-only")
        tools.profile = app.agent.tools.profile
        policy = DYNAMIC_STRUCTURED if interview.review and interview.messages else STRICT_STRUCTURED
        fixed = [*app.agent.fixed, {"role": "system", "content": policy}]
        agent = Agent(app.agent.client, session, tools, fixed, ui, app.args.max_rounds,
                      app.args.context_chars, app.args.context_tokens)
        state = dict(interview.state, previous_context=_history(app))
        request = request_text(prompt, interview.messages, interview.remaining, state)

        def investigate():
            if not agent.run(request, interactive=False):
                raise ValueError("澄清未完成，未开始执行任务。")
            return checked_reply(agent, deepcopy(interview).propose)[0]

        return app.ui.run_action(investigate, client=agent.client, processes=manager)
    finally:
        totals = app.session.data["usage"]
        for field in ("prompt", "completion", "cached", "reasoning"):
            usage = session.data["usage"]
            if field in usage:
                add_usage(totals, {field: usage[field]})
            if usage.get(field + "_missing"):
                totals[field + "_missing"] = True
        manager.close()
        session.close()
        ui.close()


def _handoff(prompt, interview):
    if not interview.messages:
        return prompt
    # Keep the original task first (including explicit Skill mentions). Questions
    # are model proposals, never user approvals. Preserve the answers verbatim.
    lines = [prompt, "", "澄清记录"]
    for i, message in enumerate(interview.messages):
        label = "助手提问" if message["role"] == "candidate" else "我的答复"
        lines.append(f'{label} {i // 2 + 1}  ' + json.dumps(message["content"], ensure_ascii=False))
    lines.append("按原任务范围与审批要求执行。提问中的假设需经答复确认，未决高风险操作暂停。")
    return "\n".join(lines)


def clarify_task(app, prompt):
    if app.pending_images:
        raise ValueError("澄清仅支持文本和工作区文件，待发附件已保留。")
    interview = Interview(app.args.max_questions, dynamic=app.args.clarify_policy == "dynamic")
    app.ui.notice("需求澄清 · 只读调查，最多提问 " + str(interview.limit) + " 次。输入 /stop 取消本次任务。")
    while not interview.stop:
        proposal = interview.propose(_plan(app, prompt, interview))
        if proposal is None:
            break
        app.ui.notice(f"问题 {interview.limit - interview.remaining + 1}/{interview.limit}  "
                      + app.redact(proposal["question"]))
        reply = app.ui.ask("答复")
        if not reply or reply in ("/stop", "/quit", "/exit"):
            app.ui.notice("已取消，本次任务未执行。")
            return None
        interview.answer(app.redact(reply))
    app.ui.notice(f"澄清结束，已回答 {interview.limit - interview.remaining} 个问题。")
    return _handoff(prompt, interview)
