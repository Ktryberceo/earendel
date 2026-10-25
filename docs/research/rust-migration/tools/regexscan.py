import ast, sys, re, glob, collections
root = sys.argv[1]
feat = collections.Counter(); per = collections.Counter(); total = 0; lits = collections.Counter()
look = re.compile(r'\(\?(=|!|<=|<!)'); back = re.compile(r'\\[1-9]|\(\?P=')
for f in sorted(glob.glob(root + '/scripts/*.py')):
    tree = ast.parse(open(f).read())
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == 're' and n.args:
            a = n.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                p = a.value; total += 1; name = f.split('/')[-1]
                lits[name] += 1
                if look.search(p): feat['lookaround'] += 1; per[name+':look'] += 1
                if back.search(p): feat['backref'] += 1; per[name+':back'] += 1
                if '(?i' in p: feat['inline_flags'] += 1
                if re.search(r'[^\x00-\x7f]', p): feat['non_ascii_literal'] += 1
                if '\\b' in p: feat['word_boundary'] += 1
                flags = [ast.unparse(k.value) for k in n.keywords if k.arg=='flags'] + [ast.unparse(x) for x in n.args[1:]]
                if any('I' in x or 'IGNORECASE' in x for x in flags): feat['IGNORECASE'] += 1
            else:
                feat['dynamic_pattern'] += 1
print('literal patterns', total); print(dict(feat)); print(dict(per)); print(lits.most_common(12))
