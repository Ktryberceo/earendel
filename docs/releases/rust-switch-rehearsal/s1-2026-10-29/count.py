import csv,sys
res={r['test']:r for r in csv.DictReader(open(sys.argv[1]+'/results.tsv'),delimiter='\t')}
pm={r['python_test']:r for r in csv.DictReader(open('tests/port-map.tsv'),delimiter='\t')}
den=[t for t,r in pm.items() if r['status']!='plugin']
ok=set(); strict=set()
for t in den:
    r=res.get(t); st=pm[t]['status']
    if r and r['python']=='pass' and r['rust']=='pass' and r['rust_calls'] not in ('','0'): ok.add(t); strict.add(t)
    elif st in ('rust_test','scenario') and not (r and r['rust'] in ('fail','error')): ok.add(t)
print('denominator',len(den),'proven',len(ok),f'{100*len(ok)/len(den):.1f}%','target',-(-len(den)*9//10),'strict',len(strict),f'{100*len(strict)/len(den):.1f}%')
missing=[t for t in den if t not in res]; print('port-map rows not in results:',len(missing))
diff=[t for t,r in res.items() if r['python']=='pass' and r['rust'] in ('fail','error')]
import collections
print('pass python / fail ports:',len(diff), dict(collections.Counter(pm.get(t,{}).get('status','unmapped') for t in diff)))
