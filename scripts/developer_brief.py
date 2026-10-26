"""Spec first (M1.8): a structured brief before any project code.

The first step of a project job turns the person's request into a brief: goal, numbered
requirements, interfaces, constraints, acceptance checks and open questions. The original
request is never replaced: the developer and the reviewer read both, and the request stays
authoritative. The chat shows "Ecco cosa preparo: …". When an open question would change what
gets built and has no reasonable default, the job asks before writing code; every other gap
gets a stated default.

One local-model call with structured output, on the job's model. If it fails or times out the
job continues from the request alone: the brief helps, it never blocks.
"""
import json
import os
import re

# Medium writes about 8-10 tokens/s (LEARNINGS 2026-10-16); a full brief is a few hundred
# tokens, so 4 minutes is ample and still small next to a 20-40 minute project.
BRIEF_LIMIT_S = 240
BRIEF_TOKENS = 3000
MAX_ITEMS = 30

_LIST = {'type': 'array', 'items': {'type': 'string', 'maxLength': 400}, 'maxItems': 12}
BRIEF_SCHEMA = {
    'type': 'object',
    'properties': {
        'goal': {'type': 'string', 'maxLength': 400},
        'summary': {'type': 'string', 'maxLength': 600},
        'requirements': {'type': 'array', 'items': {'type': 'string', 'maxLength': 400},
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
    },
    'required': ['goal', 'summary', 'requirements', 'interfaces', 'constraints', 'acceptance', 'open_questions'],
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
  observable result.
- open_questions: only gaps that would change what gets built. Set changes_result to true
  only when the answer changes the result substantially and no reasonable default exists;
  otherwise false, with the default you will use. Prefer defaults: asking costs the user
  a round trip. Ask only about what the person wants (what it does, shows or reads), never
  about how to build it: languages, libraries, frameworks and APIs are yours to choose within
  the environment, so such a question always has changes_result false.
- When the request names a technique or a behaviour (it learns from data, a neural network, it
  predicts, it watches the screen, it keeps data across restarts), keep it as its own requirement
  that says what the program must really do, and add an acceptance check that a simpler
  shortcut would fail. For a program that learns: it fits its parameters on part of the data,
  measures the error on data it did not see, and compares it with a naive guess.
- summary: two or three sentences for the person: what will be built, in plain words. It is shown
  after "Ecco cosa preparo:", so do not start with "I understood" or repeat it. The environment says
  which language each field is written in.
</rules>

<output>Return only the JSON object required by the schema.</output>'''


ENVIRONMENT = {
    'rust': 'Rust: one main.rs compiled directly by rustc, standard library only, no crates (no egui, '
            'eframe, iced, tokio, serde, clap). A window app on the Mac uses the host\'s built-in macOS '
            'module (window, drawing, keys and the features it documents), never a GUI crate.',
    'python': 'Python 3 standard library only (no numpy, pandas, requests, flask).',
    'node': 'Node.js built-in modules only (no express or other npm packages).',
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
        brief[key] = [t for t in (text(item, 400) for item in items[:limit]) if t]
    questions = value.get('open_questions')
    if not isinstance(questions, list):
        raise ValueError('invalid_brief')
    brief['open_questions'] = [
        {'question': text(q.get('question'), 300), 'changes_result': q.get('changes_result') is True,
         'default': text(q.get('default'), 300) or ''}
        for q in questions[:5] if isinstance(q, dict) and text(q.get('question'), 300)]
    if not brief['goal'] or not brief['requirements']:
        raise ValueError('invalid_brief')
    return brief


async def make_brief(model, request, runtime, timeout=BRIEF_LIMIT_S, chat=None, files=None):
    """(brief, metrics); raises ValueError('invalid_brief') or the transport's error."""
    if chat is None:
        from developer_tools import chat_turn as chat
    reply, metrics = await chat(model, brief_messages(request, runtime, files), [], timeout,
                                format_schema=BRIEF_SCHEMA, num_predict=BRIEF_TOKENS)
    try:
        value = json.loads(reply.get('content') or '')
    except ValueError:
        raise ValueError('invalid_brief') from None
    return validate(value), metrics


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
    return json.dumps({key: brief[key] for key in ('goal', 'requirements', 'interfaces', 'constraints', 'acceptance')}
                      | {'assumed_defaults': [q['default'] for q in brief.get('open_questions', []) if q.get('default')]},
                      ensure_ascii=False, indent=1)
