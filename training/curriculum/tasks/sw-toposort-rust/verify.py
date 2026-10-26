"""sw-toposort-rust: build main.rs and feed it dependency lists the verifier generates.

Truth: the verifier's own computation on random DAGs and graphs with cycles (fixed seeds): Kahn's
algorithm with a min-heap for the order; for cycles, Kosaraju's strongly connected components to
find the smallest task on a cycle, then a breadth-first search with sorted neighbours for the
shortest, alphabetically first route back to it. Each generated order is also checked to respect
every dependency, and each expected cycle to be made of real dependencies.
"""
import heapq
import random
import re
import string
import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402


def normalise(deps):
    graph = {t: set(d) for t, d in deps.items()}
    for d in [d for ds in deps.values() for d in ds]:
        graph.setdefault(d, set())
    return graph


def kahn(graph):
    missing = {t: len(d) for t, d in graph.items()}
    dependents = {t: [] for t in graph}
    for t, ds in graph.items():
        for d in ds:
            dependents[d].append(t)
    heap = [t for t, n in missing.items() if n == 0]
    heapq.heapify(heap)
    order = []
    while heap:
        t = heapq.heappop(heap)
        order.append(t)
        for u in dependents[t]:
            missing[u] -= 1
            if missing[u] == 0:
                heapq.heappush(heap, u)
    return order


def on_cycle(graph):
    """Tasks lying on some cycle (Kosaraju, iterative)."""
    seen, finish = set(), []
    for root in sorted(graph):
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(sorted(graph[root])))]
        while stack:
            node, it = stack[-1]
            for nxt in it:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append((nxt, iter(sorted(graph[nxt]))))
                    break
            else:
                stack.pop()
                finish.append(node)
    reverse = {t: [] for t in graph}
    for t, ds in graph.items():
        for d in ds:
            reverse[d].append(t)
    component, result = {}, set()
    for root in reversed(finish):
        if root in component:
            continue
        members, todo = [root], [root]
        component[root] = root
        while todo:
            node = todo.pop()
            for prev in reverse[node]:
                if prev not in component:
                    component[prev] = root
                    members.append(prev)
                    todo.append(prev)
        if len(members) > 1 or root in graph[root]:
            result.update(members)
    return result


def cycle_from(graph, start):
    parent, queue, seen = {}, deque([start]), {start}
    while queue:
        node = queue.popleft()
        for dep in sorted(graph[node]):
            if dep == start:
                path = [node]
                while path[-1] in parent:
                    path.append(parent[path[-1]])
                return list(reversed(path)) + [start]
            if dep not in seen:
                seen.add(dep)
                parent[dep] = node
                queue.append(dep)
    raise AssertionError('start is not on a cycle')


def truth(deps):
    """('order', [tasks]) or ('cycle', [tasks])."""
    graph = normalise(deps)
    order = kahn(graph)
    if len(order) == len(graph):
        position = {t: i for i, t in enumerate(order)}
        assert all(position[d] < position[t] for t, ds in graph.items() for d in ds)
        return 'order', order
    cyclic = on_cycle(graph)
    assert cyclic, 'Kahn left tasks but no cycle was found'
    path = cycle_from(graph, min(cyclic))
    assert all(b in graph[a] for a, b in zip(path, path[1:]))
    return 'cycle', path


def make_names(rng, n):
    letters = string.ascii_lowercase
    pool = set()
    while len(pool) < n:
        roll = rng.random()
        if roll < 0.7:
            name = ''.join(rng.choice(letters) for _ in range(rng.randint(1, 6)))
        elif roll < 0.85:
            name = rng.choice(['lib', 'app', 'test', 'core', 'net', 'ui']) + rng.choice(['-', '_', '.', '/']) + str(rng.randint(0, 99))
        else:
            name = ''.join(rng.choice(string.ascii_letters + string.digits) for _ in range(rng.randint(2, 5)))
        pool.add(name)
    return sorted(pool)


def random_dag(rng, n, density):
    names = make_names(rng, n)
    rng.shuffle(names)  # names[i] may depend only on names[j], j < i
    deps = {}
    for i, name in enumerate(names):
        k = min(i, int(rng.expovariate(1 / density))) if i else 0
        deps[name] = set(rng.sample(names[:i], k)) if k else set()
    return deps, names


def add_cycles(rng, deps, names, count):
    for _ in range(count):
        if rng.random() < 0.15:
            name = rng.choice(names)
            deps[name].add(name)
            continue
        i, j = sorted(rng.sample(range(len(names)), 2))
        # names[j] (later) may already reach names[i]; make it certain with a short chain.
        deps[names[i]].add(names[j])
        hop = names[rng.randrange(i, j)] if j - i > 1 and rng.random() < 0.5 else names[i]
        deps[names[j]].add(hop)
        if hop != names[i] and rng.random() < 0.5:
            deps[hop].add(names[i])
    return deps


def render(rng, deps, undeclared=0.2, messy=True):
    """Input text: lines in random order, some tasks split over two lines, some never declared."""
    lines = []
    referenced = {d for ds in deps.values() for d in ds}
    for task, ds in deps.items():
        ds = list(ds)
        rng.shuffle(ds)
        if not ds and task in referenced and rng.random() < undeclared:
            continue  # appears only as a dependency
        if len(ds) > 1 and rng.random() < 0.25:
            cut = rng.randint(1, len(ds) - 1)
            lines.append((task, ds[:cut]))
            lines.append((task, ds[cut:] + ds[:1]))
        else:
            lines.append((task, ds + (ds[:1] if ds and rng.random() < 0.1 else [])))
    rng.shuffle(lines)
    text = []
    for task, ds in lines:
        if messy:
            sep = rng.choice([' ', '  ', '\t'])
            text.append(rng.choice(['', ' ']) + f'{task}:' + ''.join(sep + d for d in ds) + rng.choice(['', ' ']))
            if rng.random() < 0.05:
                text.append('')
        else:
            text.append(f'{task}:' + ''.join(' ' + d for d in ds))
    return '\n'.join(text) + '\n'


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-toposort-rust')
    src = v.copy_project(project, work / 'src', ('.rs',))
    verdict = v.Verdict(keep)
    if not (src / 'main.rs').is_file():
        verdict.fail('there is no main.rs in the delivered project')
        verdict.finish('nothing to build')
    binary = v.build_rust(src, work, verdict)
    stats = {'runs': 0, 'orders': 0, 'cycles': 0, 'tasks': 0}

    def run(text):
        stats['runs'] += 1
        return v.run([str(binary)], work, stdin=text.encode(), exec_allow=[binary], timeout=30)

    def expect(name, text, deps=None):
        kind, expected = truth(deps if deps is not None else parse(text))
        result = run(text)
        if result.timed_out:
            verdict.fail(f'{name}: no answer within 30 s')
            return False
        ok = True
        if kind == 'order':
            stats['orders'] += 1
            got = v.normalize(result.text)
            want = '\n'.join(expected)
            ok = verdict.check(got == want, f'{name}: printed a different build order for {len(expected)} tasks, '
                                            f'{v.first_difference(got, want)}')
            ok = verdict.check(result.code == 0, f'{name}: exit code {result.code} without a cycle '
                                                 f'({result.tail(120)})') and ok
        else:
            stats['cycles'] += 1
            want = 'cycle: ' + ' -> '.join(expected)
            lines = [l.strip() for l in result.stderr.decode('utf-8', 'replace').splitlines() if l.strip()]
            ok = verdict.check(want in lines, f'{name}: for a graph with a cycle stderr said '
                                              f'{" | ".join(lines)[:160]!r}, expected {want[:160]!r}')
            ok = verdict.check(result.code == 2, f'{name}: exit code {result.code} with a cycle, expected 2') and ok
            ok = verdict.check(result.stdout.strip() == b'', f'{name}: printed an order although there is a cycle') and ok
        stats['tasks'] = max(stats['tasks'], len(normalise(deps if deps is not None else parse(text))))
        if not ok:
            verdict.save(name, text)
        return ok

    # The request's two examples.
    expect('example', 'app: lib util\nlib: core\nutil: core\ntest: app\n')
    expect('example-cycle', 'b: a\na: c\nc: b d\nd: a\n')
    expect('self-dependency', 'x: y\ny: y\nz: x\n')
    expect('empty input', '')
    expect('one task', 'solo:\n')
    expect('duplicated lines', 'x: b\nx: a a\nb:\nx: b\n')

    failures = 0
    for seed in range(1, 61):
        rng = random.Random(seed)
        n = rng.choice([3, 5, 8, 12, 20, 40, 80])
        deps, names = random_dag(rng, n, rng.choice([0.7, 1.5, 3]))
        if seed % 2 == 0:
            deps = add_cycles(rng, deps, names, rng.randint(1, 3))
        if not expect(f'graph-{seed}', render(rng, deps), deps):
            failures += 1
            if failures >= 4:
                break

    # Beyond a toy: thousands of tasks, with and without cycles.
    rng = random.Random(31337)
    deps, names = random_dag(rng, 3000, 3)
    expect('big-dag', render(rng, deps), deps)
    deps = add_cycles(rng, deps, names, 2)
    expect('big-cycle', render(rng, deps), deps)

    # Malformed lines.
    for name, text, number in [('no colon', 'a: b\nb c\n', 2), ('empty task name', 'a: b\n\nc:\n: d\n', 4)]:
        result = run(text)
        stderr = result.stderr.decode('utf-8', 'replace')
        verdict.check(result.code == 1, f'{name}: exit code {result.code} for a malformed line, expected 1')
        verdict.check(re.search(rf'\b{number}\b', stderr) is not None,
                      f'{name}: the error message does not give line {number}: {stderr.strip()[:120]!r}')
        verdict.check(result.stdout.strip() == b'', f'{name}: printed an order for malformed input')

    verdict.finish(f"{stats['runs']} runs: {stats['orders']} orders and {stats['cycles']} cycle reports checked "
                   f"exactly (up to {stats['tasks']} tasks), examples, self-dependency, empty input, merged lines, "
                   f"malformed lines")


def parse(text):
    deps = {}
    for line in text.splitlines():
        if line.strip():
            task, rest = line.split(':', 1)
            deps.setdefault(task.strip(), set()).update(rest.split())
    return deps


if __name__ == '__main__':
    main()
