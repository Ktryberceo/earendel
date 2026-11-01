"""Usage: python3 -I scripts/list-mcp-tools.py <stdio MCP server> <out.json>: its tools/list, network denied
(sandbox-exec), with a dummy GitHub token. For docs/measurements/deferred-connector-tools.md."""
import json, subprocess, sys
binary, out = sys.argv[1], sys.argv[2]
profile = '(version 1)(allow default)(deny network*)'
p = subprocess.Popen(['sandbox-exec', '-p', profile, binary, 'stdio'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                     env={'GITHUB_PERSONAL_ACCESS_TOKEN': 'ghp_' + 'x' * 36, 'PATH': '/usr/bin:/bin', 'HOME': '/tmp'})
def send(m): p.stdin.write(json.dumps(m) + '\n'); p.stdin.flush()
def recv():
    while True:
        line = p.stdout.readline()
        if not line: raise SystemExit('closed: ' + p.stderr.read()[-2000:])
        m = json.loads(line)
        if 'id' in m: return m
send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'measure', 'version': '0'}}})
recv()
send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
tools, cursor, i = [], None, 2
while True:
    send({'jsonrpc': '2.0', 'id': i, 'method': 'tools/list', 'params': ({'cursor': cursor} if cursor else {})}); i += 1
    r = recv()['result']; tools += r['tools']; cursor = r.get('nextCursor')
    if not cursor: break
p.kill()
json.dump(tools, open(out, 'w'))
print(len(tools), 'tools;', sum(1 for t in tools if (t.get('annotations') or {}).get('readOnlyHint')), 'read-only')
