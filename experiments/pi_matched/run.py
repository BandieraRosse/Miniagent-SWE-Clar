"""One Pi-Matched run per task. Persist every checkpoint and reuse the frozen answer for grading."""
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import time
import tempfile
import traceback
import json
from pathlib import Path

from prepare import ROOT, LAB, SRC, H, CAT, SNAP, config, read, sha
sys.path[:0] = [str(H), str(SNAP)]
os.environ['SWECLAR_RUNTIME_CATALOG'] = str(CAT)
from runtime.composition import build_engine
from runtime.retries import advance, should_continue, pending_error
from runtime.delivery_contract import require_experiment_ready
from llm import RoleConfig
from experiments.sweclar.grade import grade, save_once

DATA = SRC / 'SWE-Clar'


def make_engine(task, folder):
    cfg = config()
    profile = cfg['candidate']
    profile['api_key'] = os.environ[profile.pop('api_key_env')]
    engine, _, _ = build_engine(task, tasks_dir=DATA/'tasks', state_dir=folder, profile=profile,
        client_config=RoleConfig.from_profile(cfg['client']), judge_config=RoleConfig.from_profile(cfg['judge']),
        supervisor_config=RoleConfig.from_profile(cfg['supervisor']))
    engine.audit_judge = None  # use standalone paper rubric as in MiniAgent
    return engine


def start(engine):
    current = engine.create_run(benchmark_mode='clarify', execution_mode='auto', experiment_version='pi-matched-v1')
    return engine.finish_initialization(current['session_id'])


def preflight():
    require_experiment_ready(DATA)
    m = read(ROOT/'manifest.json')
    assert all(sha(H/f) == h for f,h in m['files'].items()) and sha(CAT) == m['catalog']
    assert m['tasks'] == read(Path(__file__).with_name('tasks.json'))
    assert len(m['tasks']) == 49
    for t in m['tasks']:
        assert (ROOT.parent/'refresh-main-066'/f'{t}-G1'/'protocol.json').exists()
    return m['tasks']


def check():
    os.environ['SWECLAR_API_KEY']='offline-placeholder'
    os.environ['SWECLAR_RUNTIME_CATALOG']=str(LAB/'sweclar-build/catalog.json')
    from runtime.models import BudgetState
    from runtime.actions import charge_ask
    import prompts
    assert 'bash' not in prompts.CODING_SYSTEM
    with tempfile.TemporaryDirectory(dir=ROOT) as d:
        engine = make_engine('SWECLAR-013',Path(d))
        state = start(engine)
        b = BudgetState.model_validate(state['budget'])
        assert b.dialogue_round_limit == 3
        for i in range(3):
            b = charge_ask(b, []).budget
            assert b.dialogue_rounds_used == i+1
        assert not charge_ask(b, []).accepted
        print('013 offline initialized',state['cursor'], b.dialogue_rounds_used)
    subprocess.run(['docker','version','--format','{{.Server.Version}}'], check=True)


def record(folder, data):
    tmp = folder/'progress.tmp'
    tmp.write_text(json.dumps(data), encoding='utf-8')
    tmp.replace(folder/'progress.json')


def evaluate(t, mode):
    folder = ROOT/t
    start_time = time.monotonic()
    if mode == 'new':
        folder.mkdir(mode=0o700)
        save_once(folder/'protocol.json', dict(task=t,group='Pi-Matched',rounds=3,effort='high',max_chars=600))
    engine = make_engine(t,folder)
    if mode == 'new':
        c = start(engine)
        (folder/'sid').write_text(c['session_id'],encoding='utf-8')
    else:
        c = engine.repository.get_session((folder/'sid').read_text(encoding='utf-8'))
        engine._check_run_contract(c)
        if c['status']=='failed' and pending_error(c):
            c = engine.retry(c['session_id'])
    sid = c['session_id']
    while True:
        b=c['budget']
        e=pending_error(c) or {}
        progress=dict(cursor=c['cursor'],status=c['status'],rounds=b['dialogue_rounds_used'],
                      error=e.get('code'),retry=sum((c.get('automatic_retries') or {}).values()),
                      seconds=round(time.monotonic()-start_time))
        record(folder, progress)
        print(t,*progress.values(),flush=True)
        assert b['dialogue_rounds_used'] <= 3
        audit=(c['branches'].get('audit') or {}).get('output')
        if audit:
            save_once(folder/'audit.json',dict(task=t,answer=audit))
        if not should_continue(c,engine.TERMINAL):
            break
        c=advance(engine,sid)
    if c['status']!='succeeded':
        raise RuntimeError('incomplete run')
    metrics=c['branches']['coding']['metrics']
    assert not metrics['evaluation_incomplete']
    save_once(folder/'metrics.json',metrics)
    if mode != 'verify':
        grading(t)


def grading(t):
    from prepare import CFG
    grade(SRC,ROOT/t,CFG,True)


def worker(t,mode):
    cmd=[sys.executable,'-B','-u',__file__,'child',t,mode]
    proc=subprocess.run(cmd,stdin=subprocess.DEVNULL,stderr=subprocess.PIPE)
    if proc.returncode:
        print(t, 'interrupted',proc.returncode,flush=True)
    return proc.returncode


def wait_for_first():
    while not (ROOT/'SWECLAR-030/grading/summary.json').exists():
        if (ROOT/'SWECLAR-030/finished').exists() or all((ROOT/t/'progress.json').exists() for t in read(ROOT/'manifest.json')['tasks']):
            return
        time.sleep(5)


if __name__=='__main__':
    os.umask(0o022)
    if sys.argv[1]=='child':
        t,mode=sys.argv[2:]
        try:
            if mode=='grade':
                grading(t)
            else:
                evaluate(t,mode)
        except Exception as exc:
            safe=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
            print(t,type(exc).__name__,safe[-5:],flush=True)
            sys.exit(1)
    else:
        tasks=preflight()
        if sys.argv[1]=='check':
            check()
        else:
            mode=sys.argv[1]
            assert mode in ('new','resume','grade','verify')
            jobs=sys.argv[2:] or [t for t in tasks if not (ROOT/t).exists()]
            assert jobs and len(jobs)==len(set(jobs)) and set(jobs)<=set(tasks)
            secret=sys.stdin.readline().strip()
            assert secret
            os.environ['SWECLAR_API_KEY']=secret
            print('Dispatch', len(jobs),mode,flush=True)
            with ThreadPoolExecutor(max_workers=20) as pool:
                if mode=='new' and len(jobs)==48 and 'SWECLAR-030' not in jobs:
                    pool.submit(wait_for_first)
                failures=list(pool.map(lambda t:worker(t,mode),jobs))
            print('Exited',len(jobs),'incomplete',sum(bool(x) for x in failures))
            sys.exit(int(any(failures)))
