#!/usr/bin/env python3
"""L3 for sw-markdown-html-rust: the delivered converter on hidden Markdown documents (the request's
example, 9 hand-written documents that mix every rule, 300 documents generated with a fixed seed)
compared byte for byte with the verifier's own implementation of the subset the request defines."""
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

ESCAPABLE = set('\\`*_[]()#-')
SPACE = ' \t\n'


def html(text):
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def code_end(text, i):
    """Index after the closing backtick of a code span starting at i, or None."""
    close = text.find('`', i + 1)
    return None if close < 0 else close + 1


def closer(text, start, double):
    """Index of the closing delimiter for an opener ending at `start`, or None."""
    j = start
    while j < len(text):
        c = text[j]
        if c == '\\' and j + 1 < len(text) and text[j + 1] in ESCAPABLE:
            j += 2
        elif c == '`' and code_end(text, j):
            j = code_end(text, j)
        elif text.startswith('**', j):
            if double and text[j - 1] not in SPACE:
                return j
            j += 2
        elif c == '*':
            if not double and text[j - 1] not in SPACE:
                return j
            j += 1
        else:
            j += 1
    return None


def inline(text):
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == '\\' and i + 1 < len(text) and text[i + 1] in ESCAPABLE:
            out.append(html(text[i + 1]))
            i += 2
            continue
        if c == '`' and code_end(text, i):
            end = code_end(text, i)
            out.append('<code>' + html(text[i + 1:end - 1]) + '</code>')
            i = end
            continue
        if c == '[':
            k = i + 1
            while k < len(text) and not (text[k] == ']' and text[k - 1] != '\\'):
                k += 1
            if k < len(text) and text.startswith('(', k + 1):
                close = text.find(')', k + 2)
                if close >= 0 and not any(ch in SPACE for ch in text[k + 2:close]):
                    out.append(f'<a href="{html(text[k + 2:close])}">{inline(text[i + 1:k])}</a>')
                    i = close + 1
                    continue
        if c == '*':
            double = text.startswith('**', i)
            width = 2 if double else 1
            after = i + width
            if after < len(text) and text[after] not in SPACE:
                end = closer(text, after, double)
                if end is not None:
                    tag = 'strong' if double else 'em'
                    out.append(f'<{tag}>{inline(text[after:end])}</{tag}>')
                    i = end + width
                    continue
            out.append('*' * width)
            i += width
            continue
        out.append(html(c))
        i += 1
    return ''.join(out)


FENCE = re.compile(r'```([A-Za-z0-9_+-]*)')
HEADING = re.compile(r'(#{1,6}) (.*)')
ITEM = re.compile(r'((?:  )*)(- |\d+\. )(.*)')


def is_item(line):
    return ITEM.fullmatch(line)


def render_list(node):
    tag = node['tag']
    lines = [f'<{tag}>']
    for text, children in node['items']:
        if children:
            lines.append(f'<li>{inline(text)}')
            for child in children:
                lines += render_list(child)
            lines.append('</li>')
        else:
            lines.append(f'<li>{inline(text)}</li>')
    return lines + [f'</{tag}>']


def convert(source):
    lines = source.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        if line.strip(' ') == '':
            i += 1
            continue
        fence = FENCE.fullmatch(line)
        if fence:
            body, i = [], i + 1
            while i < len(lines) and lines[i] != '```':
                body.append(html(lines[i]) + '\n')
                i += 1
            i += 1
            attribute = f' class="language-{fence.group(1)}"' if fence.group(1) else ''
            out.append(f'<pre><code{attribute}>' + ''.join(body) + '</code></pre>')
            continue
        heading = HEADING.fullmatch(line)
        if heading:
            level = len(heading.group(1))
            out.append(f'<h{level}>{inline(heading.group(2).strip(" "))}</h{level}>')
            i += 1
            continue
        if is_item(line):
            stack, tops = [], []
            while i < len(lines) and is_item(lines[i]):
                match = is_item(lines[i])
                level, tag = len(match.group(1)) // 2, 'ul' if match.group(2) == '- ' else 'ol'
                del stack[level + 1:]
                if len(stack) == level + 1 and stack[level]['tag'] != tag:
                    stack.pop()
                if len(stack) == level:
                    node = {'tag': tag, 'items': []}
                    (tops if level == 0 else stack[level - 1]['items'][-1][1]).append(node)
                    stack.append(node)
                stack[level]['items'].append((match.group(3).strip(' '), []))
                i += 1
            for node in tops:
                out += render_list(node)
            continue
        paragraph = []
        while i < len(lines):
            line = lines[i]
            if line.strip(' ') == '' or FENCE.fullmatch(line) or HEADING.fullmatch(line) or is_item(line):
                break
            paragraph.append(line.strip(' '))
            i += 1
        out.append('<p>' + inline('\n'.join(paragraph)) + '</p>')
    return ''.join(block + '\n' for block in out)


EXAMPLE = ('# Titolo *bello*\n\nTesto con **forte** e `a<b`\n  seconda riga.\n- uno\n  1. [link](http://x.it/?a=1&b=2)\n'
           '- due\n\n```rust\nfn main() {}\n```\n')
HAND = {
    'the request example': EXAMPLE,
    'headings of every level and look-alikes': '# uno\n## due **forte**\n### tre\n#### quattro\n##### cinque\n###### sei\n'
                                               '####### sette\n#senza spazio\n  # rientrato\n\\# escape\n',
    'nested emphasis and code inside emphasis': 'Prima *a **b** c* poi **a *b* c** e *x `*` y* fine.\n'
                                                'Spazi: 2 * 3 * 4 e ** non forte ** e *aperto senza chiusura\n'
                                                '*su due\nrighe* e **anche `codice **` qui**\n',
    'escapes and HTML specials': 'Escape \\*non em\\* e \\`non codice\\` e \\[non link\\](x) e \\\\ e \\q e \\_\n'
                                 'HTML <b>grassetto</b> & "virgolette" e `<tag attr="v">&amp;`\n',
    'links': 'Vai a [sito **bello**](https://es.it/a?b=1&c="2") oppure [`cmd`](u) e [rotto] (x) e [spazio](a b)\n'
             'e *[enfasi](dentro)* e [\\]escape](z) e [aperto senza fine\n',
    'nested lists with type changes': '- a\n  - a1\n    1. a1x\n    2. a1y\n  - a2\n- b\n1. dopo il cambio\n2. due\n  - figlio\n'
                                      '- di nuovo puntata\n\nTesto dopo.\n- lista\n  - figlio\n- fratello\nparagrafo subito dopo\n',
    'code blocks': '```\n# non un titolo\n- non una lista\n<b>&"</b> *non em*\n\n   rientrata\n```\nTesto\n```py\n```\n'
                   '```c++\nint a = b < c;\n```\nfine\n```\naperto fino alla fine\n  ultima',
    'paragraph interrupted by every block': 'riga uno\n# titolo\nriga due\n- elemento\nriga tre\n```\ncodice\n```\nriga quattro   \n'
                                            '   riga cinque\n\n\n\n12. numerato\n3) non numerato\n',
    'empty document': '',
    'only blank lines': '\n   \n\n',
}

WORDS = ['casa', 'Arc', 'però', 'dati', 'x<y', 'a&b', '"ok"', 'fine.', '1.', 'v2', '#tag', 'tra-trattino', 'a_b']


def phrase(rng, depth=0, inside=()):
    """Inline text; emphasis, strong and links never nest inside themselves."""
    parts = []
    for _ in range(rng.randint(1, 6)):
        roll = rng.random()
        word = rng.choice(WORDS)
        if roll < 0.5 or depth >= 2:
            parts.append(word)
        elif roll < 0.6 and 'em' not in inside:
            parts.append('*' + phrase(rng, depth + 1, inside + ('em',)) + '*')
        elif roll < 0.7 and 'strong' not in inside:
            parts.append('**' + phrase(rng, depth + 1, inside + ('strong',)) + '**')
        elif roll < 0.77:
            parts.append('`' + rng.choice(['x*y', '<a>', '**', 'a\\*b', 'c & d']) + '`')
        elif roll < 0.83 and 'link' not in inside:
            parts.append(f'[{phrase(rng, depth + 1, inside + ("link",))}](http://h.it/{word}?q=1&r=2)')
        elif roll < 0.9:
            parts.append(rng.choice(['\\*', '\\[', '\\\\', '\\q', '\\`', '\\#', '\\_']) + word)
        elif roll < 0.95 and depth == 0:
            parts.append(rng.choice(['2 * 3', '**aperto', '*aperto', '`solo', '[solo', 'a ** b', 'x]y']))
        else:
            parts.append(word)
    return ' '.join(parts)


def document(rng):
    while True:
        blocks = []
        for _ in range(rng.randint(1, 9)):
            roll = rng.random()
            if roll < 0.15:
                blocks.append('#' * rng.randint(1, 7) + rng.choice([' ', ' ', '']) + phrase(rng))
            elif roll < 0.5:
                blocks.append('\n'.join(rng.choice(['', '  ']) + rng.choice(WORDS[:4]) + ' ' + phrase(rng)
                                        for _ in range(rng.randint(1, 3))))
            elif roll < 0.8:
                items, level = [], 0
                for _ in range(rng.randint(1, 7)):
                    level = rng.randint(0, level + 1) if items else 0
                    marker = rng.choice(['- ', '- ', f'{rng.randint(1, 12)}. '])
                    items.append('  ' * level + marker + phrase(rng))
                blocks.append('\n'.join(items))
            else:
                lines = [rng.choice(['# x', '- y', '<p>"&"</p>', '*a*', '', '  rientro', 'a ``` b'])
                         for _ in range(rng.randint(0, 4))]
                blocks.append('```' + rng.choice(['', 'rust', 'js']) + '\n' + '\n'.join(lines) + ('\n```' if lines else '```'))
        text = ''.join(block + rng.choice(['\n', '\n\n', '\n\n\n']) for block in blocks)
        if '***' not in text:
            return text


def main():
    project, keep = v.arguments()
    work = v.workdir('sw-markdown')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    rng = random.Random(8086)
    cases = list(HAND.items()) + [(f'generated document {n + 1}', document(rng)) for n in range(300)]
    failures = 0
    for name, source in cases:
        expected = convert(source)
        result = v.run([str(binary)], work, stdin=source.encode(), exec_allow=[binary], timeout=10)
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: the converter did not finish normally (exit {result.code}): {result.tail(200)}')
            failures += 1
        elif result.text != expected:
            failures += 1
            if failures <= 6:
                verdict.save(f'{name.replace(" ", "-")}.md', source)
                verdict.save(f'{name.replace(" ", "-")}.got', result.stdout)
                verdict.fail(f'{name}: HTML differs at ' + v.first_difference(result.text, expected)
                             + ('' if v.normalize(result.text) != v.normalize(expected) else ' (final newline)'))
        if failures > 6:
            verdict.fail(f'more than 6 of {len(cases)} documents differ; stopped comparing')
            break
    verdict.finish(f'{len(cases)} Markdown documents compared byte for byte with the specified HTML')


if __name__ == '__main__':
    main()
