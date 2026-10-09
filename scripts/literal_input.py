"""Lossless literal-TXT input adapter for the pinned Open WebUI 0.11.4 UI.

Only the audited RichTextInput chunk is changed, in the existing local proxy.
Never guess minifier symbols on another build. No clipboard/prompt cache or
request rewriting: serialization always reads the editor's current document.
"""
import hashlib

PREFIX = '/earendel/ui/literal-v1'
CHUNK = '/_app/immutable/chunks/BCYN5LlE.js'
SHA256 = '9cda4840053aa3c7284725f4b18dcbe6b07bc22bce16d376d6534961dfa21696'

JAVASCRIPT = r'''
function earendelLiteralCandidate(text) {
  const outer = text.split('```', 1)[0];
  return /^\s*(crea|esporta|salva|create|export|save)\b/i.test(outer) &&
    /\bTXT\b/i.test(outer) &&
    /(con questo testo esatto|contenente esattamente|with this exact text|containing exactly)\s*:/i.test(outer);
}
function earendelLiteralDocument(doc) {
  function text(node) {
    if (node.type === 'text') return node.text;
    if (node.type === 'hardBreak') return '\n';
    if (!['doc', 'paragraph', 'codeBlock'].includes(node.type)) throw new Error('unsupported input node');
    const content = (node.content || []).map(text).join(node.type === 'doc' ? '\n' : '');
    if (node.type === 'codeBlock') return '```' + (node.attrs?.language || '') + '\n' + content + '\n```';
    return content;
  }
  try { return text(doc); } catch (_) { return null; }
}
function earendelLiteralMarkdown(doc, fallback) {
  const current = earendelLiteralDocument(doc);
  return current !== null && earendelLiteralCandidate(current) ? current : fallback;
}
function earendelLiteralPaste(view, event) {
  return earendelLiteralCandidate(event.clipboardData?.getData('text/plain') || '') ||
    earendelLiteralCandidate(earendelLiteralDocument(view.state.doc.toJSON()) || '');
}
'''

# Audited onTransaction, handlePaste and onValueChange in RichTextInput.svelte.
REPLACEMENTS = (
    ('g()({html:De,json:We,md:et})',
     'et=earendelLiteralMarkdown(We,et),g()({html:De,json:We,md:et})'),
    ('handlePaste:(T,N)=>{var ee;if(!z()||!E())',
     'handlePaste:(T,N)=>{var ee;if(!z()||!E()||earendelLiteralPaste(T,N))'),
    ('if(P()===""){b().commands.clearContent(),ct();return}v()?Hp(P(),T)',
     'ee=earendelLiteralMarkdown(T,ee);if(P()===""){b().commands.clearContent(),ct();return}v()?Hp(P(),T)'),
)


def patch_chunk(payload):
    if hashlib.sha256(payload).hexdigest() != SHA256:
        raise ValueError('Unsupported Open WebUI input build')
    source = payload.decode('utf-8')
    for before, after in REPLACEMENTS:
        if source.count(before) != 1:
            raise ValueError('Unsupported Open WebUI input shape')
        source = source.replace(before, after, 1)
    return (JAVASCRIPT + source).encode('utf-8')


def asset_path(route):
    """Version the complete module graph so an old immutable chunk is not reused."""
    if route.startswith(PREFIX + '/_app/immutable/') or route == PREFIX + '/static/loader.js':
        return route[len(PREFIX):]
    return route


def html(payload):
    return (payload.replace(b'/_app/immutable/', (PREFIX + '/_app/immutable/').encode())
            .replace(b'/static/loader.js', (PREFIX + '/static/loader.js').encode()))
