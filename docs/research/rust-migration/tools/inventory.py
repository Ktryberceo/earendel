import ast, sys, os, re, json, subprocess
root = sys.argv[1]
os.chdir(root)
files = subprocess.check_output(['git','ls-files','scripts/*.py']).decode().split()
files = [f for f in files if '/developer-support/' not in f]
mods = {os.path.basename(f)[:-3].replace('-','_'): f for f in files}
stdlib = sys.stdlib_module_names
rows = {}
for name, f in sorted(mods.items()):
    src = open(f).read()
    tree = ast.parse(src)
    imps = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names: imps.add(a.name.split('.')[0])
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            imps.add(n.module.split('.')[0])
    internal = sorted(i for i in imps if i in mods)
    std = sorted(i for i in imps if i in stdlib)
    third = sorted(i for i in imps if i not in mods and i not in stdlib)
    feats = {
      're_calls': len(re.findall(r'\bre\.(compile|search|match|fullmatch|sub|findall|finditer|split)\(', src)),
      'subprocess': len(re.findall(r'subprocess\.(run|Popen|check_output|call|check_call)', src)),
      'sandbox_exec': src.count('sandbox-exec'),
      'docker': len(re.findall(r'\bdocker\b', src)),
      'ollama_api': len(re.findall(r'/api/(chat|generate|ps|show|tags|pull|embed)', src)),
      'owui_api': len(re.findall(r'/api/v1/', src)),
      'threads': len(re.findall(r'threading\.(Thread|Lock|RLock|Event|Condition)', src)),
      'asyncio': src.count('asyncio.'),
      'json_schema': src.count('"type": "object"') + src.count("'type': 'object'"),
      'ctypes': src.count('ctypes'),
      'defs': sum(isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) for n in ast.walk(tree)),
      'classes': sum(isinstance(n,ast.ClassDef) for n in ast.walk(tree)),
    }
    rows[name] = dict(file=f, lines=src.count('\n'), internal=internal, stdlib=std, third=third, **feats)
json.dump(rows, open(sys.argv[2],'w'), indent=1)
for k,v in sorted(rows.items(), key=lambda kv:-kv[1]['lines']):
    print(f"{k:32} {v['lines']:5} re={v['re_calls']:3} sp={v['subprocess']:2} sbx={v['sandbox_exec']} dk={v['docker']} oll={v['ollama_api']} owui={v['owui_api']} thr={v['threads']} aio={v['asyncio']} ct={v['ctypes']} third={v['third']} int={v['internal']}")
