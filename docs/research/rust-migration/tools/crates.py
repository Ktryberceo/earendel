import json, sys, urllib.request, time
names = sys.argv[2:]
out = {}
for n in names:
    req = urllib.request.Request(f'https://crates.io/api/v1/crates/{n}', headers={'User-Agent': 'earendel-migration-research (persona@example.com)'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.load(r)
    except Exception as e:
        out[n] = {'error': str(e)}; print(n, 'ERROR', e); continue
    c = d['crate']; vs = d.get('versions') or []
    mv = c.get('max_stable_version') or c.get('max_version')
    v = next((x for x in vs if x['num'] == mv), vs[0] if vs else {})
    row = {'version': mv, 'license': v.get('license'), 'released': (v.get('created_at') or '')[:10],
           'created': c['created_at'][:10], 'downloads': c['downloads'], 'recent': c.get('recent_downloads'),
           'repo': c.get('repository'), 'msrv': v.get('rust_version')}
    out[n] = row
    print(f"{n:22} {row['version']:14} {str(row['license']):38} rel {row['released']} since {row['created']} dl {row['downloads']:>11,} {row['repo']}")
    time.sleep(1.1)
json.dump(out, open(sys.argv[1], 'w'), indent=1)
