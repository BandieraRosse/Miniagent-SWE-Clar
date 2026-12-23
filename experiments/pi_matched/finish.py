"""Grade only missing units of existing immutable submissions. No access to candidate execution."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import subprocess
import sys
import time

from prepare import ROOT, SRC, config, read, sha
from extract import numeric, requests
from experiments.sweclar.grade import collect, digest, save_once

HELPER = SRC / "audit/grade_saved_answer.py"
RUBRIC = HELPER.with_name("understanding_judge.txt")
PROFILE = config()["judge"]["pi_profile"]


def checked(t):
    d=ROOT/t
    answer=read(d/'audit.json')
    assert answer["task"]==t
    inputs=list(requests(SRC/'SWE-Clar/tasks'/t,answer['answer']))
    folder=d/'grading'
    folder.mkdir(exist_ok=True,mode=0o700)
    save_once(folder/'manifest.json',dict(task=t,inputs=digest(inputs),prompt=digest(RUBRIC.read_text(encoding='utf8')),
                                        helper=sha(HELPER),profile=digest(PROFILE)))
    for req in inputs:
        target=folder/(req['target_ru_id']+'.json')
        if target.exists():
            numeric(target,req)
    return inputs


def score(t):
    folder=ROOT/t/'grading'
    inputs=checked(t)
    for req in inputs:
        name=req['target_ru_id']
        source=folder/(name+'.input.json')
        target=folder/(name+'.json')
        save_once(source,req)
        if target.exists():
            continue
        cmd=[sys.executable,'-B',HELPER,'--input',source,'--output',target,'--model',PROFILE['model'],
             '--base-url',PROFILE['base_url'],'--key-env',PROFILE['api_key_env']]
        for delay in [0,20,60]:
            if target.exists():
                break
            time.sleep(delay)
            begin=time.monotonic()
            try:
                p=subprocess.run(cmd,stdin=subprocess.DEVNULL,capture_output=True,timeout=425)
                info=p.stderr.decode(errors='replace')
                codes=re.findall(r'\b(?:4\d\d|5\d\d)\b',info)
                labels=re.findall(r'^([a-zA-Z_.]+(?:Error|Exception|Timeout)):',info,re.MULTILINE)
                status=dict(exit=p.returncode,errors=labels[-2:],http=codes[-1:])
            except subprocess.TimeoutExpired:
                status=dict(timeout=True)
            status['seconds']=round(time.monotonic()-begin,1)
            save_once(folder/f'{name}-resume-{time.time_ns()}.json',status)
            print(t,name,status,flush=True)
        if target.exists():
            numeric(target,req)
    if any(not (folder/(q['target_ru_id']+'.json')).exists() for q in inputs):
        return False
    if any(numeric(folder/(q['target_ru_id']+'.json'),q)['conflict'] for q in inputs):
        print(t,'flagged',flush=True)
    else:
        result=collect(folder,inputs,PROFILE["model"],RUBRIC.read_text(encoding='utf8'))
        save_once(folder/'summary.json',dict(task=t,**result))
    return True


if __name__=='__main__':
    os.umask(0o077)
    jobs=sys.argv[3:]
    workers=int(sys.argv[2])
    assert 1<=workers<=20 and jobs and len(set(jobs))==len(jobs)
    assert set(jobs)<=set(read(ROOT/'manifest.json')['tasks'])
    for t in jobs:
        assert (ROOT/t/'metrics.json').exists()
        checked(t)
    os.environ['SWECLAR_API_KEY']=sys.stdin.readline().strip()
    assert os.environ['SWECLAR_API_KEY']
    with ThreadPoolExecutor(max_workers=workers) as pool:
        okay=list(pool.map(score,jobs))
    print(len(jobs), 'checked', sum(okay),'all units available')
    sys.exit(int(not all(okay)))
