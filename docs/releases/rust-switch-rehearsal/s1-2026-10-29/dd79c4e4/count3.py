import csv,sys,collections
res={r['test']:r for r in csv.DictReader(open(sys.argv[1]+'/results.tsv'),delimiter='\t')}
pm={r['python_test']:r for r in csv.DictReader(open('tests/port-map.tsv'),delimiter='\t')}
den=[t for t,r in pm.items() if r['status']!='plugin']
target=-(-len(den)*9//10)
def reached(t):
    r=res.get(t); return bool(r and r['python']=='pass' and r['rust']=='pass' and r['rust_calls'] not in ('','0'))
native={'rust_test','scenario'}
rule={t for t in den if reached(t) or pm[t]['status'] in native}
snippet={t for t in den if reached(t) or (pm[t]['status'] in native and not (res.get(t) and res[t]['rust'] in ('fail','error')))}
strict={t for t in den if reached(t)}
print('status',dict(collections.Counter(pm[t]['status'] for t in den)),'denominator',len(den),'target',target)
for name,s in (('rule (native proofs count)',rule),('snippet (no credit when failing with ports)',snippet),('strict (Rust reached in this run)',strict)):
    print(f'{name}: {len(s)} = {100*len(s)/len(den):.1f}%')
print('rule rows not proven:',dict(collections.Counter(pm[t]['status'] for t in den if t not in rule)))
print('shim not reached:',[t for t in den if pm[t]['status']=='shim' and not reached(t)])
