"""Read-only comparison of the frozen experiment traces. Output aggregate counts only."""
from collections import Counter
from watch import session
from prepare import read, ROOT, SNAP, sha, SRC
from report import read_csv

print("snapshot", sha(SNAP/'snapshot.json'))
for name in ('miniagent/tools/strict.py','experiments/sweclar/candidate.py','miniagent/clarification/prompts.py','miniagent/clarification/policy.py'):
    assert sha(SNAP/name)==read(SNAP/'snapshot.json')['files'][name]
print("release root",sorted(f.name for f in SRC.iterdir() if not f.name.startswith('.')))
for g in ('G1','G2-W','G2-W+'):
    questions=[]
    changes=[]
    stops=Counter()
    for r in read_csv('mini_scores.csv'):
        if r['group']!=g:
            continue
        folder=ROOT.parent/'refresh-main-066'/(r['task']+'-'+g)
        if not (folder/'frozen.json').exists():
            rec=ROOT.parent/'recovery-066-v1'/folder.name
            folder=rec/'clarify'/str(read(rec/'clarify.json')['attempt'])
        data=read(folder/'dialogue.json')
        stops[data['stop']]+=1
        msgs=[read(p) for p in sorted(folder.glob('exchange-?.json'))]
        assert len(msgs)==int(r['rounds']) and sum(len(v['question']) for v in msgs)==int(r['question_chars'])
        questions.extend(v.get('question_count') for v in msgs)
        changes.extend(e['preferred']!=e['selected'] for e in data['events'] if e.get('selected'))
    print(g,'stops',stops,'rounds',len(questions),'atoms',sum(x or 0 for x in questions),Counter(questions),'changed',sum(changes),len(changes))
counts=Counter()
questions=[]
for task in read(ROOT/'manifest.json')['tasks']:
    c=session(ROOT/task)
    msgs=c['dialogue']['messages']
    for v in c['dialogue']['exposure_ledger']:
        questions.append(v.get('supervisor_question_count'))
    obs=c['frozen_context']['evidence']['candidate_observations']
    first=[e['tool'] for ob in obs for e in ob['tool_events']]
    counts['pre_read_tasks']+=int('read' in first)
    counts['pre_reads']+=first.count('read')
    ev=[e for a in c['branches']['coding']['actions'] for e in a['model_trace']['tool_events']]
    seq=[e['tool'] for e in ev]
    counts['post_read_tasks']+=int(any('read' in seq[i+1:] for i,t in enumerate(seq) if t in ('write','edit')))
    counts['edit_error']+=sum(bool(e.get('is_error')) for e in ev if e['tool'] in ('write','edit'))
    counts['edit_error_then_edit_tasks']+=int(any(e.get('is_error') and e['tool'] in ('write','edit') and set(seq[i+1:]) & {'write','edit'} for i,e in enumerate(ev)))
    counts['edit_read_edit']+=int(any(t=='read' and set(seq[:i]) & {'write','edit'} and set(seq[i+1:]) & {'write','edit'} for i,t in enumerate(seq)))
    counts.update(seq)
print('Pi',counts, 'rounds',len(questions),'atoms',sum(x or 0 for x in questions),Counter(questions))
print([str(f.relative_to(SRC)) for f in SRC.rglob('*') if '.git' not in f.parts and 'node_modules' not in f.parts and 'tasks' not in f.parts and any(x in f.name.lower() for x in ['result','luna','score','trajectory','prediction','leaderboard'])][:30])
