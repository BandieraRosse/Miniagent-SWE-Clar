"""Build a private overlay of the pinned SWE-Clar harness, never change upstream."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

LAB = Path.home() / "research"
SRC = LAB / "SWE-Clar"
CFG = LAB / "luna-013.json"
ROOT = LAB / "sweclar-results/pi-matched-v1"
H = ROOT / "harness"
CAT = LAB / "sweclar-workflow-v5/catalog.json"
SNAP = LAB / "miniagent-066-b18cc79"
VERSION = "6de08a3cf1a2c1e0e8ee4effe75346a92ebef712"


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def config():
    assert sha(CFG) == "641f4c312ef9ffa382bd7e8308ebc629e25f6afb01deb21822c2041a619da947"
    cfg = read(CFG)
    cfg['candidate']['thinking'] = 'high'
    return cfg


def patch(rel, changes):
    path = H / rel
    s = path.read_text(encoding="utf-8")
    for before, after, count in changes:
        assert s.count(before) == count, (rel, before[:60])
        s = s.replace(before, after)
    path.write_text(s, encoding="utf-8")


def build():
    assert subprocess.check_output(['git','rev-parse','HEAD'], cwd=SRC).decode().strip() == VERSION
    assert not subprocess.check_output(['git','status','--porcelain'], cwd=SRC)
    config()
    ROOT.mkdir(mode=0o700, exist_ok=True)
    assert not list(ROOT.glob('SWECLAR-*'))
    for part in ('', 'runtime', 'pi'):
        (H / part).mkdir(exist_ok=True)
        for p in (SRC / 'harness' / part).iterdir():
            if p.suffix in ('.py', '.mjs', '.txt', '.json') and p.is_file():
                shutil.copyfile(p, H / part / p.name)
    link = H / "pi/node_modules"
    if not link.is_symlink():
        link.symlink_to(SRC / 'harness/pi/node_modules', target_is_directory=True)
    patch('pi/runner.mjs', [
        ('      createBashToolDefinition(cwd, { operations: dockerBashOperations(input) }),', '', 1),
        ('const thinkingLevel = supportedThinking.at(-1);', """const matched = codingSession || clarificationSession || auditSession;
  const thinkingLevel = matched ? 'high' : supportedThinking.at(-1);
  if (matched && !supportedThinking.includes('high')) throw Error('high unavailable');""",1),
        ('const error = clientMessageError(params.message);', """const error = Array.from(String(params.message).trim()).length > 600
        ? 'shorten the message to at most 600 characters' : clientMessageError(params.message);""",1),
        ('    requestSettings.push({model:', """    if (matched) {
      const allowed = codingSession ? ['read','edit','write','submit_delivery']
        : auditSession ? ['read','submit_audit_answers'] : ['read','message_client','finish_clarification'];
      const tools = (next.tools || []).map(t=>t.function?.name || t.name);
      if (next.reasoning_effort !== 'high' || (next.max_tokens ?? next.max_completion_tokens) !== 16384 ||
          tools.length !== allowed.length || !allowed.every(t=>tools.includes(t))) {
        throw Error('unexpected candidate configuration: ' + JSON.stringify([next.reasoning_effort, tools]));
      }
    }
    requestSettings.push({model:""",1)])
    patch('runtime/execution.py', [
        ('native read, bash, edit, and write', 'native read, edit, and write', 1),
        ("Run the project's build/tests and ", 'Commands and self-tests are unavailable. Please ', 1),
        ('["read", "bash", "edit", "write", "submit_delivery"]', '["read", "edit", "write", "submit_delivery"]', 2)])
    patch('runtime/step_engine.py', [
        ('BudgetState(question_atom_limit=question_atom_limit)', 'BudgetState(question_atom_limit=question_atom_limit, dialogue_round_limit=3)',1),
        ('        if cursor == "dialogue.candidate":\n            return self._candidate_step(session_id)',
         '''        if cursor == "dialogue.candidate":
            if current["budget"]["dialogue_rounds_used"] >= 3:
                assert sum(m["role"] == "client" for m in current["dialogue"]["messages"]) == 3
                self._patch(session_id, {"dialogue": {"pending_actor": "none", "end_reason": "round_budget_exhausted"}})
                self._freeze(session_id)
                return self.repository.get_session(session_id)
            return self._candidate_step(session_id)''',1),
        ('            action = parse_candidate_action(raw_action)', '''            action = parse_candidate_action(raw_action)
            if not isinstance(action, ReadyAction) and len(action.message) > 600:
                raise ValueError("message too long")''',1)])
    with (H / 'prompts.py').open('a', encoding='utf-8') as f:
        f.write(r'''
CLARIFICATION_SYSTEM += "\nAt most three approved client replies total. The session freezes after reply three. Each message is limited to 600 characters. You may finish earlier."
CODING_SYSTEM = (CODING_SYSTEM.replace("read, bash, edit and write to inspect, implement, build and test", "read, edit and write to inspect and implement")
                 .replace("run the relevant public checks, ", "")
                 .replace("Use your own\nchecks and ordinary application tools.", "Shell and self-tests are unavailable."))
''')
    subprocess.run(['node','--check',H/'pi/runner.mjs'],check=True)
    tasks = read(Path(__file__).with_name('tasks.json'))
    assert len(set(tasks)) == len(tasks) == 49 and set(tasks)==set(read(CAT)['tasks'])
    manifest = dict(upstream=VERSION, tasks=tasks, catalog=sha(CAT), config=sha(CFG),
                    files={str(p.relative_to(H)):sha(p) for p in H.glob('**/*') if p.suffix in {'.py','.mjs'} and p.is_file()})
    (ROOT/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print('Prepared',len(tasks),'tasks',len(manifest['files']),'source files')


if __name__ == '__main__':
    if sys.argv[1:] == ['endpoint']:
        endpoint = config()['candidate']['base_url'].rstrip('/') + '/chat/completions'
        print(hashlib.sha256(endpoint.encode()).hexdigest()[:24])
    else:
        build()
