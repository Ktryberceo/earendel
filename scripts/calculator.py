"""Exact arithmetic on this Mac.

The expression is parsed, limited to arithmetic, and evaluated twice.
A number that does not match that result is not an answer.
"""

import ast
import re
from decimal import Decimal, InvalidOperation

MAX_NODES = 64
MAX_ABS = Decimal("1e12")
MAX_EXPONENT = 8

OPS = {
    ast.Add: lambda left, right: left + right,
    ast.Sub: lambda left, right: left - right,
    ast.Mult: lambda left, right: left * right,
    ast.Div: lambda left, right: left / right,
    ast.FloorDiv: lambda left, right: left // right,
    ast.Mod: lambda left, right: left % right,
}

WORD_OPS = (
    ("moltiplicato per", "*"),
    ("multiplied by", "*"),
    ("divided by", "/"),
    ("diviso per", "/"),
    ("diviso", "/"),
    ("più", "+"),
    ("piu", "+"),
    ("plus", "+"),
    ("meno", "-"),
    ("minus", "-"),
    ("times", "*"),
    ("volte", "*"),
    ("per", "*"),
)

TOKEN = re.compile(r"\d+(?:\.\d+)?|[()]|[+\-*/%]")
NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")
WRAPPER = {
    "calcola",
    "calculate",
    "compute",
    "quanto",
    "fa",
    "vale",
    "what",
    "is",
    "the",
    "result",
    "of",
    "please",
    "rispondi",
    "soltanto",
    "solo",
    "esclusivamente",
    "con",
    "il",
    "lo",
    "la",
    "un",
    "una",
    "numero",
    "number",
    "only",
    "reply",
    "with",
    "answer",
    "dimmi",
    "scrivi",
    "esattamente",
    "per",
    "favore",
    "grazie",
    "equals",
    "uguale",
    "a",
}


class Result:
    def __init__(self, ok, expression, value, text, reason, shown=""):
        self.ok = ok
        self.expression = expression
        self.value = value
        self.text = text
        self.reason = reason
        # What the chat shows: the steps, one operation per line, when there is more than one.
        self.shown = shown or text

    def __repr__(self):
        return f"Result(ok={self.ok}, text={self.text!r}, reason={self.reason})"


def _fail(expression, reason):
    return Result(False, expression, None, "", reason)


def format_value(value):
    integral = value.to_integral_value()
    if value == integral:
        return str(integral)
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        try:
            value = Decimal(str(node.value))
        except InvalidOperation:
            return None
        if not value.is_finite():
            return None
        return value
    return None


def _eval_node(node, depth=0):
    if depth > 32:
        raise ValueError("overflow")
    literal = _literal(node)
    if literal is not None:
        return literal
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _eval_node(node.operand, depth + 1)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and (type(node.op) in OPS or isinstance(node.op, ast.Pow)):
        left = _eval_node(node.left, depth + 1)
        right = _eval_node(node.right, depth + 1)
        if isinstance(node.op, ast.Pow):
            return _power(left, right)
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise ZeroDivisionError
        value = OPS[type(node.op)](left, right)
        if not value.is_finite() or abs(value) > MAX_ABS:
            raise ValueError("overflow")
        return value
    raise ValueError("unsafe")


def _power(left, right):
    if right != right.to_integral_value():
        raise ValueError("unsafe")
    exponent = int(right)
    if exponent < 0 or exponent > MAX_EXPONENT:
        raise ValueError("overflow")
    value = left ** exponent
    if not value.is_finite() or abs(value) > MAX_ABS:
        raise ValueError("overflow")
    return value


SYMBOLS = {ast.Add: "+", ast.Sub: "−", ast.Mult: "×", ast.Div: "÷", ast.FloorDiv: "//", ast.Mod: "mod", ast.Pow: "^"}


def _operand(node):
    text = format_value(_eval_node(node))
    return f"({text})" if text.startswith("-") else text


def _steps(node, lines):
    """One line per operation, in the order the result is computed."""
    if isinstance(node, ast.BinOp):
        _steps(node.left, lines)
        _steps(node.right, lines)
        lines.append(f"{_operand(node.left)} {SYMBOLS[type(node.op)]} {_operand(node.right)} = {format_value(_eval_node(node))}")
    elif isinstance(node, ast.UnaryOp):
        _steps(node.operand, lines)


def _explain(body, text):
    lines = []
    _steps(body, lines)
    if len(lines) < 2:
        return text
    return "Passaggi:\n" + "\n".join(f"- {line}" for line in lines) + f"\n\nRisultato: {text}"


def _safe(tree):
    count = 0
    for node in ast.walk(tree):
        count += 1
        if count > MAX_NODES:
            return False
        if isinstance(node, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Load)):
            continue
        if type(node) in OPS or isinstance(node, (ast.UAdd, ast.USub, ast.Pow)):
            continue
        return False
    return True


def verify(expression):
    """Parse and evaluate. The second pass must match the first."""
    raw = (expression or "").strip()
    if not raw or len(raw) > 200:
        return _fail(raw, "syntax")
    try:
        tree = ast.parse(raw, mode="eval")
    except SyntaxError:
        return _fail(raw, "syntax")
    if not _safe(tree):
        return _fail(raw, "unsafe")
    numbers = [node for node in ast.walk(tree) if _literal(node) is not None]
    if len(numbers) < 2:
        return _fail(raw, "syntax")
    try:
        first = _eval_node(tree.body)
        second = _eval_node(tree.body)
    except ZeroDivisionError:
        return _fail(raw, "zero")
    except (ValueError, InvalidOperation, ArithmeticError):
        return _fail(raw, "overflow")
    if first != second or not first.is_finite():
        return _fail(raw, "overflow")
    text = format_value(first)
    return Result(True, raw, first, text, "ok", _explain(tree.body, text))


def _prepare(text):
    work = (text or "").casefold()
    for sign, symbol in (("×", "*"), ("✕", "*"), ("✖", "*"), ("⋅", "*"), ("·", "*"), ("÷", "/"), ("−", "-")):
        work = work.replace(sign, symbol)
    work = re.sub(r"(?<=\d)\s*x\s*(?=\d)", " * ", work)
    work = re.sub(r"(?<=\d),(?=\d)", ".", work)
    for word, symbol in WORD_OPS:
        work = re.sub(
            rf"(?<=\d)\s+{re.escape(word)}\s+(?=\d)",
            f" {symbol} ",
            work,
        )
    return work


def _spans(work):
    matches = list(TOKEN.finditer(work))
    found = []
    seen = set()
    for start in range(len(matches)):
        for end in range(start + 1, len(matches) + 1):
            chunk = work[matches[start].start() : matches[end - 1].end()]
            if not re.fullmatch(r"[\d.+\-*/%()\s]+", chunk):
                continue
            if not re.search(r"[+\-*/%]", chunk):
                continue
            key = re.sub(r"\s+", "", chunk)
            if key in seen:
                continue
            seen.add(key)
            found.append(chunk.strip())
    return found


def _compact(text):
    return re.sub(r"\s+", "", text or "")


def _contained(smaller, larger):
    left = _compact(smaller)
    right = _compact(larger)
    return left in right and left != right


def _is_request(text, span):
    remaining = _prepare(text).replace(span, " ", 1)
    words = re.findall(r"[^\W\d_]+", remaining, flags=re.UNICODE)
    return all(word in WRAPPER for word in words)


def _maximal(items):
    kept = []
    for item in items:
        if any(_contained(item.expression, other.expression) for other in items if other is not item):
            continue
        kept.append(item)
    return kept


def extract(text, embedded=False):
    """Return the expression this message is asking to compute, if it is one."""
    work = _prepare(text)
    candidates = [verify(span) for span in _spans(work)]
    ok = _maximal([item for item in candidates if item.ok])
    chosen = [item for item in ok if embedded or _is_request(text, item.expression)]
    if len(chosen) == 1:
        return chosen[0]
    failed = _maximal(
        [
            item
            for item in candidates
            if not item.ok and item.reason in ("zero", "overflow") and _is_request(text, item.expression)
        ]
    )
    if len(failed) == 1 and not chosen:
        return failed[0]
    return None


def answer_matches(prose, verified_text):
    """True only when every number in the reply is the verified value."""
    if not verified_text:
        return False
    try:
        expected = Decimal(verified_text)
    except InvalidOperation:
        return False
    found = NUMBER.findall(prose or "")
    if not found:
        return False
    try:
        values = [Decimal(item.replace(",", ".")) for item in found]
    except InvalidOperation:
        return False
    return all(value == expected for value in values)


def _check():
    assert verify("(3 + 9) * 4 / 2").text == "24"
    assert verify("17 * 23").text == "391"
    assert extract("17 × 23?").text == "391"
    assert extract("17 x 23?").text == "391"
    assert verify("1 / 0").reason == "zero"
    assert verify("__import__('os').system('id')").reason in ("syntax", "unsafe")
    assert verify("importo + 2").reason == "unsafe"
    found = extract("Quanto fa 18 più 30? Rispondi soltanto con il numero.")
    assert found and found.text == "48"
    assert extract("def prezzo(n):\n    return n * 3 + 1\n\nQuanto restituisce prezzo(7)?") is None
    assert answer_matches("24", "24")
    assert answer_matches("Il valore è 24.", "24") is True
    assert answer_matches("48", "24") is False
    assert answer_matches("", "24") is False
    print("ok")


if __name__ == "__main__":
    _check()
