import json, sys
for line in open(sys.argv[1]):
    d = json.loads(line)
    if d.get('phase') != 'split run':
        if d.get('phase') in ('sealed tests on the change', 'all edits', 'judge_job') or 'step' in d:
            print({k: v for k, v in d.items() if k != 'states'})
        continue
    s = d['subjects']; nums = sorted(s, key=int); o = d['outcomes']
    first = next((i for i, x in enumerate(o) if x != 'Passed'), None)
    stop = s.get(str(first + 2), {}).get('end') if first is not None else None
    durs = [round(s[n].get('end', 0) - s[n].get('ready', 0), 1) for n in nums[1:]]
    gaps = [round(s[nums[i]].get('start', 0) - s[nums[i - 1]].get('end', 0), 2) for i in range(1, len(nums))]
    boots = [round(s[n].get('ready', 0) - s[n].get('start', 0), 2) for n in nums]
    print(d['seconds'], d['state'], ''.join('P' if x == 'Passed' else x[0] for x in o), 'first_fail', first,
          'stop_at', stop, 'tests', durs, 'gap_sum', round(sum(gaps), 1), 'boot_sum', round(sum(boots), 1))
