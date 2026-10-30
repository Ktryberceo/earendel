"""Spec first (M1.8): a structured brief before any project code.

The first step of a project job turns the person's request into a brief: goal, numbered
requirements, interfaces, constraints, acceptance checks and open questions. The original
request is never replaced: the developer and the reviewer read both, and the request stays
authoritative. The chat shows "Ecco cosa preparo: …". When an open question would change what
gets built and has no reasonable default, the job asks before writing code; every other gap
gets a stated default.

One local-model call with structured output, on the job's model. If it fails or times out the
job continues from the request alone: the brief helps, it never blocks.

The brief contradicted the request in all three runs of Claude inside Earendel (2026-10-25): a
reworded record numbering, a typo in an exact header, defaults the request ruled out, a constraint
cut at the schema's length limit, cargo commands where there is no Cargo. So the host then drops
what it can prove wrong (sanitize) and asks the model once to point at items that contradict the
request (check_brief); every dropped item is recorded. The request is shown first anyway.
"""
import json
import os
import re

# Medium writes about 8 tokens/s (LEARNINGS 2026-10-16). Its briefs measured 2,000-2,600 tokens and one hit
# the old fixed 240 s (session C, bench 2026-10-26), so the limit is the token cap at 8 tokens/s plus prompt time.
SLOWEST_TOKENS_PER_S = 8
BRIEF_TOKENS = 3000
BRIEF_LIMIT_S = BRIEF_TOKENS // SLOWEST_TOKENS_PER_S + 60
MAX_ITEMS = 30
# An item the model wrote up to this length was cut by the schema mid-word (run 2: "forbids 'e").
ITEM_CHARS = 600
CHECK_TOKENS = 1500
CHECK_LIMIT_S = CHECK_TOKENS // SLOWEST_TOKENS_PER_S + 60
CHECK_MAX_FLAGGED = 3

_LIST = {'type': 'array', 'items': {'type': 'string', 'maxLength': ITEM_CHARS}, 'maxItems': 12}
BRIEF_SCHEMA = {
    'type': 'object',
    'properties': {
        'goal': {'type': 'string', 'maxLength': 400},
        'summary': {'type': 'string', 'maxLength': 600},
        'requirements': {'type': 'array', 'items': {'type': 'string', 'maxLength': ITEM_CHARS},
                         'minItems': 1, 'maxItems': MAX_ITEMS},
        'interfaces': _LIST,
        'constraints': _LIST,
        'acceptance': _LIST,
        'open_questions': {'type': 'array', 'maxItems': 5, 'items': {
            'type': 'object',
            'properties': {'question': {'type': 'string', 'maxLength': 300},
                           'changes_result': {'type': 'boolean'},
                           'default': {'type': 'string', 'maxLength': 300}},
            'required': ['question', 'changes_result', 'default']}},
        # A numeric target no code can guarantee (live test 2026-10-30: "vincere nel 99%" against a person).
        'targets': {'type': 'array', 'maxItems': 4, 'items': {
            'type': 'object',
            'properties': {'asked': {'type': 'string', 'maxLength': 300}, 'feasible': {'type': 'boolean'},
                           'why': {'type': 'string', 'maxLength': 300}, 'measure': {'type': 'string', 'maxLength': 300}},
            'required': ['asked', 'feasible', 'why', 'measure']}},
    },
    'required': ['goal', 'summary', 'requirements', 'interfaces', 'constraints', 'acceptance', 'open_questions',
                 'targets'],
}

BRIEF_INSTRUCTION = '''<role>
You prepare the brief for a software job on the user's Mac. A developer will build the
software from your brief together with the original request, and an independent reviewer
will check the result against both. The original request always stays the authority.
</role>

<task>
Turn the request into a structured brief that a careful engineer could build and verify
from, without losing anything the user asked for.
</task>

<rules>
- goal: one or two sentences on what the user wants and why, in their terms.
- requirements: every capability, rule, number, name, file, format, behaviour and test the
  request states, one per item, keeping exact values. Never drop or soften a requirement,
  and add none the request does not ask for.
- Exact rules (a numbering, an output text or header, a message, a count, an order): copy the
  request's own words into the item, an exact text inside quotes. Never restate such a rule in
  other words or explain it: a reworded rule is where a brief contradicts its request.
- interfaces: what the user will touch: files, commands and arguments, inputs and outputs
  with their formats, windows, keys, endpoints.
- Files the program reads: describe their content by meaning, in the user's own words (for
  example "a column with the date and one with the amount"), never as exact header names, a
  delimiter or a layout the request does not spell out literally: real files differ from any
  guess. When attached_files shows the user's real file, its first lines are the format: do not
  ask about it.
- constraints: language and runtime; it runs offline on a Mac (no network, no packages
  beyond the standard library); where the result goes when the user says so (for example
  the Desktop); anything the user forbids.
- acceptance: concrete checks a person could do to see that it works, with the expected
  observable result, using only the commands the environment says exist.
- open_questions: only gaps that would change what gets built. Set changes_result to true
  only when the answer changes the result substantially and no reasonable default exists;
  otherwise false, with the default you will use. Prefer defaults: asking costs the user
  a round trip. Ask only about what the person wants (what it does, shows or reads), never
  about how to build it: languages, libraries, frameworks and APIs are yours to choose within
  the environment, so such a question always has changes_result false. A default must agree
  with every requirement: never one the request rules out (a count, a structure or an initial
  state the request already fixes).
- When the request names a technique or a behaviour (it learns from data, a neural network, it
  predicts, it watches the screen, it keeps data across restarts), keep it as its own requirement
  that says what the program must really do, and add an acceptance check that a simpler
  shortcut would fail. For a program that learns: it fits its parameters on part of the data,
  measures the error on data it did not see, and compares it with a naive guess.
- targets: every numeric target the request sets for the result (a success or win rate, an
  accuracy, a speed, a size, a percentage). feasible is false when no code can guarantee it, because
  it depends on chance, on what the user does or on data the program does not control; then why
  says so in one sentence, and measure gives the criterion the checks will use instead: the
  conditions under which the target can hold and the value expected otherwise. feasible is true,
  with why empty, when the code alone can meet it. Keep the user's words in requirements as well.
  An empty list when the request sets no such target.
- summary: two or three sentences for the person: what will be built, in plain words. It is shown
  after "Ecco cosa preparo:", so do not start with "I understood" or repeat it. The environment says
  which language each field is written in.
</rules>

<output>Return only the JSON object required by the schema.</output>'''


ENVIRONMENT = {
    'rust': 'Rust: one main.rs compiled directly by rustc, standard library only, no crates (no egui, '
            'eframe, iced, tokio, serde, clap). There is no Cargo (no cargo run, cargo test or Cargo.toml): '
            'the host compiles main.rs into build/app, which is how the user runs it (build/app ARGS), and '
            'runs its unit tests with rustc --test. A window app on the Mac uses the host\'s built-in macOS '
            'module (window, drawing, keys and the features it documents), never a GUI crate.',
    'python': 'Python 3 standard library only (no numpy, pandas, requests, flask; no pip). The user runs it '
              'as python3 main.py ARGS.',
    'node': 'Node.js built-in modules only (no express or other npm packages; no npm install). The user '
            'runs it as node main.js ARGS.',
}


_WORDS = {
    'Italian': {'che', 'il', 'la', 'di', 'per', 'con', 'una', 'un', 'mi', 'non', 'voglio', 'deve', 'gli',
                'dei', 'delle', 'nella', 'sono', 'fammi', 'scrivi', 'serve', 'cartella', 'quando', 'anche'},
    'English': {'the', 'and', 'with', 'that', 'for', 'should', 'must', 'write', 'want', 'need', 'from',
                'each', 'when', 'into', 'which', 'file', 'make', 'build', 'this', 'every'},
}


def request_language(text):
    """The language the person wrote in (2026-10-20: Heavy answered Italian requests in English
    although the prompt said "the language of the request"; naming it is followed far better)."""
    words = re.findall(r"[a-zàèéìòù]+", str(text).lower())
    scores = {name: sum(word in vocabulary for word in words) for name, vocabulary in _WORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] >= 3 and scores[best] > 1.5 * min(scores.values()) else None


def brief_messages(request, runtime, files=None):
    """files: [(path, first lines)] of the files attached to the request (M1.13), or None."""
    # Defaults shown to the user must be buildable here (2026-10-20: a brief promised egui).
    environment = ENVIRONMENT.get(runtime, '')
    language = request_language(request)
    # The brief guides the work in English, whatever the person's language: on Italian requests it passed
    # 2 of 3 comparable bench pairs where the Italian brief passed none, and did not invent a rule the
    # Italian one did (2026-10-25). What the person reads (summary, questions) stays in their language.
    # EARENDEL_BRIEF_LANGUAGE lets the bench compare another language.
    written = os.environ.get('EARENDEL_BRIEF_LANGUAGE') or 'English'
    if language and written == language:
        environment += f' The person writes in {language}: write every field of the brief in {language}.'
    else:
        environment += (f' The person writes in {language or "the language of the request"}: write the brief in '
                        f'{written}, except the summary and the open questions (question and default) in '
                        f'{language or "the language of the request"}: those are shown to the person.')
    attached = ''
    if files:
        attached = ('\n<attached_files note="The user\'s real files; the program reads them.">\n'
                    + '\n'.join(f'{path}, first lines:\n{lines}' for path, lines in files) + '\n</attached_files>')
    return [{'role': 'system', 'content': BRIEF_INSTRUCTION},
            {'role': 'user', 'content': f'<request>\n{request}\n</request>\n<runtime>{runtime}</runtime>'
                                        + (f'\n<environment>{environment} Every default you choose must fit '
                                           'this environment.</environment>' if environment else '') + attached}]


def validate(value):
    """A complete brief with clean strings, or ValueError('invalid_brief')."""
    def text(item, limit):
        return item.strip()[:limit] if isinstance(item, str) else None
    if not isinstance(value, dict):
        raise ValueError('invalid_brief')
    brief = {'goal': text(value.get('goal'), 400)}
    if text(value.get('summary'), 600):
        brief['summary'] = text(value.get('summary'), 600)
    for key, limit in (('requirements', MAX_ITEMS), ('interfaces', 12), ('constraints', 12), ('acceptance', 12)):
        items = value.get(key)
        if not isinstance(items, list):
            raise ValueError('invalid_brief')
        brief[key] = [t for t in (text(item, ITEM_CHARS) for item in items[:limit]) if t]
    questions = value.get('open_questions')
    if not isinstance(questions, list):
        raise ValueError('invalid_brief')
    brief['open_questions'] = [
        {'question': text(q.get('question'), 300), 'changes_result': q.get('changes_result') is True,
         'default': text(q.get('default'), 300) or ''}
        for q in questions[:5] if isinstance(q, dict) and text(q.get('question'), 300)]
    targets = value.get('targets')
    brief['targets'] = [
        {'asked': text(t.get('asked'), 300), 'feasible': t.get('feasible') is True,
         'why': text(t.get('why'), 300) or '', 'measure': text(t.get('measure'), 300) or ''}
        for t in (targets if isinstance(targets, list) else [])[:4] if isinstance(t, dict) and text(t.get('asked'), 300)]
    if not brief['goal'] or not brief['requirements']:
        raise ValueError('invalid_brief')
    return brief


def target_notes(brief):
    """One line per target the code cannot guarantee: what was asked, why, and what is checked instead."""
    notes = []
    for target in brief.get('targets') or []:
        if target.get('feasible'):
            continue
        line = f"Obiettivo «{target['asked']}»: non si può garantire."
        if target.get('why'):
            line += f" {target['why']}"
        if target.get('measure'):
            line += f" Lo verifico così: {target['measure']}"
        notes.append(line)
    return notes


# Programs that do not exist in the environment of each runtime (the brief wrote `cargo run` in runs 1, 1b, 2).
_UNAVAILABLE = re.compile(r'\b(cargo|Cargo\.toml|npm|npx|yarn|pip3?|pipenv|poetry|brew|apt(-get)?|docker)\b')
_QUOTED = re.compile(r"'([^'\n]{4,})'|\"([^\"\n]{4,})\"|`([^`\n]{4,})`|“([^”\n]{4,})”")
_FIELDS = (('requirements', 'R'), ('interfaces', 'I'), ('constraints', 'C'), ('acceptance', 'A'))


def _compact(text):
    return re.sub(r'\s+', '', text.replace('\\t', '\t').replace('\\n', '\n'))


def _repair_literals(item, request):
    """Quoted exact texts that differ from the request only in white space get the request's own text
    (runs 1 and 1b: the header 'gruppo\\tconteggio\\t somma\\tmedia' had an extra space)."""
    kept = [(char, index) for index, char in enumerate(request) if not char.isspace()]
    flat = ''.join(char for char, _ in kept)
    repaired = item
    for match in _QUOTED.finditer(item):
        quoted = next(group for group in match.groups() if group is not None)
        plain = quoted.replace('\\t', '\t').replace('\\n', '\n')
        wanted = _compact(quoted)
        if plain in request or len(wanted) < 6 or flat.count(wanted) != 1:
            continue
        at = flat.index(wanted)
        original = request[kept[at][1]:kept[at + len(wanted) - 1][1] + 1]
        if original == plain:
            continue
        if '\\t' in quoted or '\\n' in quoted:
            original = original.replace('\t', '\\t').replace('\n', '\\n')
        repaired = repaired.replace(quoted, original, 1)
    return repaired


def sanitize(brief, request, runtime):
    """(brief, dropped): items the host can prove wrong are removed or repaired, each one recorded."""
    brief, dropped = json.loads(json.dumps(brief)), []
    asked = {match.group(1).lower() for match in _UNAVAILABLE.finditer(request)}

    def clean(field, item):
        if len(item) >= ITEM_CHARS:
            dropped.append({'field': field, 'item': item, 'why': 'cut_at_limit'})
            return None
        found = [m.group(1) for m in _UNAVAILABLE.finditer(item) if m.group(1).lower() not in asked]
        if found:
            dropped.append({'field': field, 'item': item, 'why': 'unavailable_tool', 'tools': sorted(set(found))})
            return None
        repaired = _repair_literals(item, request)
        if repaired != item:
            dropped.append({'field': field, 'item': item, 'why': 'literal_repaired', 'now': repaired})
        return repaired
    for field, _ in _FIELDS:
        brief[field] = [text for text in (clean(field, item) for item in brief.get(field, [])) if text]
    for question in brief.get('open_questions', []):
        if question.get('default'):
            question['default'] = clean('default', question['default']) or ''
    return brief, dropped


def numbered_items(brief):
    """{'R1': text, ..., 'D1': default} as the contradiction check reads them."""
    numbered = {f'{prefix}{index}': text for field, prefix in _FIELDS
                for index, text in enumerate(brief.get(field, []), 1)}
    numbered.update({f'D{index}': q['default'] for index, q in
                     enumerate([q for q in brief.get('open_questions', []) if q.get('default')], 1)})
    return numbered


CHECK_SCHEMA = {
    'type': 'object',
    'properties': {'contradictions': {'type': 'array', 'maxItems': 12, 'items': {
        'type': 'object',
        'properties': {'item': {'type': 'string', 'maxLength': 8},
                       'request_says': {'type': 'string', 'maxLength': 300}},
        'required': ['item', 'request_says']}}},
    'required': ['contradictions'],
}

CHECK_INSTRUCTION = '''<role>
You check a brief written from a user's request before a developer builds from both. The request
is the authority; a brief item that says something else misleads the developer.
</role>

<task>
Compare every numbered item of the brief with the request. List each item that contradicts the
request: it states a different number, numbering, exact text, format, count, order, structure or
rule than the request does, or it is a default (D) that the request rules out. Read items that
restate an exact rule (how things are counted or numbered, an exact output, a count) word by word
against the request's sentence. For each, copy the request's own words that the item contradicts,
exactly as they are written in the request. Never list an item about something the request does
not mention: an added detail, a default for something the request leaves open, or a rule of the
environment (what is installed, how the program is built and run) is not a contradiction. When no
item contradicts the request, return an empty list.
</task>

<output>Return only the JSON object required by the schema.</output>'''


def check_messages(request, brief, runtime=None):
    rows = '\n'.join(f'{key}. {text}' for key, text in numbered_items(brief).items())
    environment = ENVIRONMENT.get(runtime or '', '')
    return [{'role': 'system', 'content': CHECK_INSTRUCTION},
            {'role': 'user', 'content': f'<request>\n{request}\n</request>\n'
                                        + (f'<environment>{environment}</environment>\n' if environment else '')
                                        + f'<brief_items>\n{rows}\n</brief_items>'}]


def _quoted_from(request, says):
    """The check's quote is the request's own text (white space and quote marks aside), as the
    reviewer's quotes must be: a paraphrase is the model's opinion, not the request."""
    strip = lambda text: re.sub(r'[\s"\'“”«»`]+', '', text).lower()
    quote = strip(says)
    return len(quote) >= 8 and quote in strip(request)


async def check_brief(model, request, brief, chat=None, timeout=CHECK_LIMIT_S, runtime=None):
    """(brief, dropped): one structured call names the items that contradict the request, quoting it;
    an item is removed only when the quote is really in the request. Replayed on the recorded briefs
    (2026-10-25): without the quote rule Heavy dropped two environment rules on a paraphrase; with it,
    Heavy drops the reworded record numbering (3/3) and one default, Medium nothing. Thinking with the
    schema timed out or broke the JSON."""
    if chat is None:
        from developer_tools import chat_turn as chat
    reply, _ = await chat(model, check_messages(request, brief, runtime), [], timeout,
                          format_schema=CHECK_SCHEMA, num_predict=CHECK_TOKENS)
    try:
        found = json.loads(reply.get('content') or '').get('contradictions')
    except (ValueError, AttributeError):
        raise ValueError('invalid_brief_check') from None
    numbered = numbered_items(brief)
    wrong = {row['item'].strip().rstrip('.'): row.get('request_says', '') for row in found or []
             if isinstance(row, dict) and isinstance(row.get('item'), str) and row['item'].strip().rstrip('.') in numbered
             and _quoted_from(request, str(row.get('request_says', '')))}
    if not wrong:
        return brief, []
    if len(wrong) > CHECK_MAX_FLAGGED:
        # Bench 2026-10-26: Heavy flagged 5 items of a sensor brief, 4 correct, each against the quote of
        # its neighbour; real contradictions flagged 1 or 2 items. Many flags mean the check misread.
        raise ValueError('check_unreliable')
    checked = json.loads(json.dumps(brief))
    for field, prefix in _FIELDS:
        checked[field] = [text for index, text in enumerate(brief.get(field, []), 1) if f'{prefix}{index}' not in wrong]
    defaults = [q for q in checked.get('open_questions', []) if q.get('default')]
    for index, question in enumerate(defaults, 1):
        if f'D{index}' in wrong:
            question['default'] = ''
    if not checked['requirements']:
        return brief, []  # never leave the developer a brief without requirements: the request is shown anyway
    return checked, [{'item': key, 'text': numbered[key], 'why': 'contradicts_request', 'request_says': says[:300]}
                     for key, says in wrong.items()]


async def make_brief(model, request, runtime, timeout=BRIEF_LIMIT_S, chat=None, files=None, check=True):
    """(brief, metrics); raises ValueError('invalid_brief') or the transport's error. The brief comes back
    sanitized and, when check is on, without the items a second call found contradicting the request; a
    failed check keeps the sanitized brief."""
    if chat is None:
        from developer_tools import chat_turn as chat
    reply, metrics = await chat(model, brief_messages(request, runtime, files), [], timeout,
                                format_schema=BRIEF_SCHEMA, num_predict=BRIEF_TOKENS)
    try:
        value = json.loads(reply.get('content') or '')
    except ValueError:
        raise ValueError('invalid_brief') from None
    brief, dropped = sanitize(validate(value), request, runtime)
    metrics = dict(metrics or {})
    if check:
        try:
            brief, contradicted = await check_brief(model, request, brief, chat=chat, timeout=min(timeout, CHECK_LIMIT_S),
                                                    runtime=runtime)
            dropped += contradicted
            metrics['check'] = f'dropped {len(contradicted)}'
        except (ValueError, OSError, TimeoutError) as error:
            metrics['check'] = f'failed: {error or type(error).__name__}'
    if dropped:
        brief['dropped'] = dropped
    return brief, metrics


def blocking_questions(brief):
    return [q for q in (brief or {}).get('open_questions', []) if q.get('changes_result')]


def understood(brief, limit=10):
    """The chat line: "Ecco cosa preparo: …" with the goal and the numbered requirements."""
    if brief.get('summary'):
        lines = ['Ecco cosa preparo: ' + brief['summary']]
    else:
        lines = ['Ecco cosa preparo: ' + brief['goal']]
        lines += [f'{i}. {item}' for i, item in enumerate(brief['requirements'][:limit], 1)]
        if len(brief['requirements']) > limit:
            lines.append(f'… e altri {len(brief["requirements"]) - limit} requisiti.')
    lines += target_notes(brief)
    assumed = [q for q in brief.get('open_questions', []) if not q.get('changes_result') and q.get('default')]
    if assumed:
        lines.append('Dove non l’hai detto, scelgo: ' + '; '.join(q['default'] for q in assumed) + '.')
    return '\n'.join(lines)


def questions_text(brief):
    asked = blocking_questions(brief)
    lines = [understood(brief), '', 'Prima di scrivere il codice mi serve sapere:']
    lines += [f'{i}. {q["question"]}' + (f' (altrimenti: {q["default"]})' if q.get('default') else '')
              for i, q in enumerate(asked, 1)]
    lines.append('Rispondi qui e riprendo da questa richiesta.')
    return '\n'.join(lines)


def render_for_model(brief):
    """The brief as the developer and the reviewer read it, after the original request."""
    # Each default says which question it answers (run 2: defaults appeared alone, in another language).
    shown = ({key: brief[key] for key in ('goal', 'requirements', 'interfaces', 'constraints', 'acceptance')}
             | {'assumed_defaults': [f'{q["question"]} -> {q["default"]}' for q in brief.get('open_questions', [])
                                     if q.get('default')]})
    if brief.get('targets'):
        shown['targets'] = brief['targets']
    return json.dumps(shown, ensure_ascii=False, indent=1)
