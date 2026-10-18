# Deliberately broken: unary minus binds tighter than ^, so -2^2 gives 4 instead of -4.
"""Line calculator: reads expressions from stdin, prints one result or error per non-empty line."""
import math
import re
import sys

TOKEN = re.compile(r'\s*(?:(\d+(?:\.\d+)?)|([A-Za-z_]\w*)|(.))')


class CalcError(Exception):
    def __init__(self, column, message):
        super().__init__(message)
        self.column = column


def tokenize(line):
    """[(kind, text, column)], ending with ('end', '', len(line) + 1)."""
    tokens, pos = [], 0
    while line[pos:].strip():
        match = TOKEN.match(line, pos)
        number, name, other = match.groups()
        column = match.start(match.lastindex) + 1
        if number:
            tokens.append(('num', number, column))
        elif name:
            tokens.append(('name', name, column))
        elif other in '+-*/^(),=':
            tokens.append(('op', other, column))
        else:
            raise CalcError(column, f'carattere non ammesso {other!r}')
        pos = match.end()
    tokens.append(('end', '', len(line) + 1))
    return tokens


class Parser:
    """Recursive descent; nodes are tuples whose second item is the column used for errors."""

    def __init__(self, tokens):
        self.tokens, self.pos = tokens, 0

    def peek(self, text=None):
        kind, value, _ = self.tokens[self.pos]
        return kind == 'op' and value == text if text else kind

    def take(self):
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def unexpected(self, missing=None):
        kind, value, column = self.tokens[self.pos]
        if kind == 'end':
            raise CalcError(column, missing or 'espressione incompleta')
        raise CalcError(column, f'simbolo inatteso {value!r}')

    def expect(self, text, missing):
        if not self.peek(text):
            self.unexpected(missing)
        return self.take()

    def line(self):
        target = None
        if self.peek() == 'name' and self.tokens[1][0] == 'op' and self.tokens[1][1] == '=':
            target = self.take()[1]
            self.take()
        node = self.expr()
        if self.peek() != 'end':
            self.unexpected()
        return target, node

    def expr(self):
        node = self.term()
        while self.peek('+') or self.peek('-'):
            _, op, column = self.take()
            node = ('bin', column, op, node, self.term())
        return node

    def term(self):
        node = self.unary()
        while self.peek('*') or self.peek('/'):
            _, op, column = self.take()
            node = ('bin', column, op, node, self.unary())
        return node

    def unary(self):
        return self.power()

    def signed(self):
        if self.peek('-'):
            _, _, column = self.take()
            return ('neg', column, self.signed())
        return self.atom()

    def power(self):
        base = self.signed()
        if self.peek('^'):
            _, _, column = self.take()
            return ('bin', column, '^', base, self.unary())
        return base

    def atom(self):
        kind, value, column = self.tokens[self.pos]
        if kind == 'num':
            self.take()
            return ('num', column, float(value))
        if kind == 'name':
            self.take()
            if not self.peek('('):
                return ('var', column, value)
            self.take()
            args = [self.expr()]
            while self.peek(','):
                self.take()
                args.append(self.expr())
            self.expect(')', 'parentesi non chiusa')
            return ('call', column, value, args)
        if self.peek('('):
            self.take()
            node = self.expr()
            self.expect(')', 'parentesi non chiusa')
            return node
        self.unexpected()


FUNCTIONS = {'sqrt': (1, 1), 'abs': (1, 1), 'min': (1, None), 'max': (1, None)}


def evaluate(node, variables):
    kind, column = node[0], node[1]
    if kind == 'num':
        return node[2]
    if kind == 'var':
        if node[2] not in variables:
            raise CalcError(column, f'variabile non definita {node[2]}')
        return variables[node[2]]
    if kind == 'neg':
        return -evaluate(node[2], variables)
    if kind == 'call':
        name, args = node[2], node[3]
        if name not in FUNCTIONS:
            raise CalcError(column, f'funzione sconosciuta {name}')
        low, high = FUNCTIONS[name]
        if len(args) < low or (high is not None and len(args) > high):
            raise CalcError(column, f'numero di argomenti sbagliato per {name}')
        values = [evaluate(arg, variables) for arg in args]
        if name == 'sqrt':
            if values[0] < 0:
                raise CalcError(column, 'radice quadrata di un numero negativo')
            return math.sqrt(values[0])
        return {'abs': lambda v: abs(v[0]), 'min': min, 'max': max}[name](values)
    op, left, right = node[2], evaluate(node[3], variables), evaluate(node[4], variables)
    if op == '+':
        return left + right
    if op == '-':
        return left - right
    if op == '*':
        return left * right
    if op == '/':
        if right == 0:
            raise CalcError(column, 'divisione per zero')
        return left / right
    if (left < 0 and right != int(right)) or (left == 0 and right < 0):
        raise CalcError(column, 'potenza non definita')
    return left ** right


def format_number(value):
    text = f'{value:.6f}'.rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


def run_line(line, variables):
    target, node = Parser(tokenize(line)).line()
    value = evaluate(node, variables)
    if target is None:
        return format_number(value)
    variables[target] = value
    return f'{target} = {format_number(value)}'


def main():
    variables = {}
    for raw in sys.stdin:
        line = raw.rstrip('\n')
        if not line.strip():
            continue
        try:
            print(run_line(line, variables))
        except CalcError as error:
            print(f'errore alla colonna {error.column}: {error}')
        sys.stdout.flush()


if __name__ == '__main__':
    main()
