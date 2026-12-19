import json, heapq, sys
runs = [json.loads(l) for l in open(sys.argv[1]) if '"split run"' in l]
edits = runs[1:]
full, early = [], []
for d in edits:
    s, o = d['subjects'], d['outcomes']
    first = next((i for i, x in enumerate(o) if x != 'Passed'), None)
    full.append(d['seconds'])
    early.append(d['seconds'] if first is None else s[str(first + 2)]['end'] + 1.0)
def makespan(durations, workers):
    ends = [0.0] * workers
    for x in durations:
        heapq.heappush(ends, heapq.heappop(ends) + x)
    return max(ends)
print('edit runs', len(edits), 'sum', round(sum(full)), 'with early stop', round(sum(early)))
for w in (4, 2):
    print(f'{w} at a time: makespan {round(makespan(full, w))} -> {round(makespan(early, w))}')
print('sealed run', runs[0]['seconds'], 'longest test', max(v['end'] - v['ready'] for k, v in runs[0]['subjects'].items() if k != '1'))
