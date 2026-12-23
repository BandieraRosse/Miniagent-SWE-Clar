"""Validate 49 container decisions without depending on the judge service."""
from statistics import mean
from collections import Counter
import sys
import json

from extract import session, stats, read, ROOT
from report import PI, GROUPS, compare, read_csv

tasks = sorted(read(ROOT/'manifest.json')['tasks'])
table = {}
events, calls, rounds = Counter(), Counter(), Counter()
missing=[]
for t in tasks:
    folder = ROOT/t
    if not (folder/'metrics.json').is_file():
        missing.append(t)
        continue
    c = session(folder)
    attrs = stats(t,c)
    b = c['branches']['coding']
    m = read(folder/'metrics.json')
    assert c['status']=='succeeded' and m==b['metrics'] and not m['evaluation_incomplete']
    assert not b['audit_output_included'] and b['base_prefix_digest']==c['branches']['audit']['base_prefix_digest']
    assert all(not unit['missing_or_skipped'] for unit in m['per_slot_results'].values())
    passes = [u['passed'] for u in m['per_slot_results'].values()]
    assert not m['resolved'] or all(passes)
    table[t,PI] = dict(ru=mean(passes), resolved=m['resolved'], n=len(passes), passed=sum(passes),**attrs)
    calls.update(attrs['calls'])
    rounds[attrs['rounds']]+=1
    events.update(attrs['tools'])

print('Verified',len(table),'missing',missing,'calls',calls,'tools',events,'rounds',rounds)
if not missing:
    for row in read_csv('mini_scores.csv'):
        assert table[row['task'],PI]['n']==int(row['ru_count'])
        table[row['task'],row['group']]=dict(ru=float(row['ru']),resolved=row['resolved']=='True')
    data=[table[t,PI] for t in tasks]
    assert len(data)==49 and sum(r['n'] for r in data)==249
    print('Pi',mean(r['ru'] for r in data),sum(r['resolved'] for r in data),sum(r['passed'] for r in data),
          mean(r['rounds'] for r in data),mean(r['question_chars'] for r in data),mean(r['reply_chars'] for r in data))
    for a,b in [(PI,'G1'),('G2-W',PI),('G2-W+',PI)]:
        for k in ('ru','resolved'):
            p=compare(tasks,table,a,b,k)
            print(a,b,k,*(round(p[key]*100,2) for key in ('delta','lo','hi')),p['win'],p['tie'],p['loss'],p['mcnemar_p'])
