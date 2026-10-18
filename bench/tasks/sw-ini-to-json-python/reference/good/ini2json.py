"""Convert an INI file (the dialect described in the request) to JSON on stdout."""
import json
import re
import sys

NAME = re.compile(r'[A-Za-z0-9_-]+')
INTEGER = re.compile(r'-?(?:0|[1-9][0-9]*)')
DECIMAL = re.compile(r'-?(?:0|[1-9][0-9]*)\.[0-9]+')
ESCAPES = {'"': '"', '\\': '\\', 'n': '\n', 't': '\t'}


class IniError(Exception):
    def __init__(self, line, reason):
        super().__init__(f'errore alla riga {line}: {reason}')


def quoted(text, line):
    """Decode a value that starts with a double quote; returns the string."""
    out, i = [], 1
    while i < len(text):
        char = text[i]
        if char == '\\':
            if i + 1 >= len(text):
                break
            if text[i + 1] not in ESCAPES:
                raise IniError(line, f'escape sconosciuto \\{text[i + 1]}')
            out.append(ESCAPES[text[i + 1]])
            i += 2
            continue
        if char == '"':
            rest = text[i + 1:].strip(' \t')
            if rest and rest[0] not in ';#':
                raise IniError(line, 'testo dopo la virgoletta di chiusura')
            return ''.join(out)
        out.append(char)
        i += 1
    raise IniError(line, 'virgolette non chiuse')


def plain(text):
    """Strip an inline comment from an unquoted value and infer its type."""
    for i, char in enumerate(text):
        if char in ';#' and (i == 0 or text[i - 1] in ' \t'):
            text = text[:i]
            break
    text = text.rstrip(' \t')
    if text in ('true', 'false'):
        return text == 'true'
    if INTEGER.fullmatch(text):
        return int(text)
    if DECIMAL.fullmatch(text):
        return float(text)
    return text


def convert(source):
    root, current = {}, None
    current = root
    for number, raw in enumerate(source.split('\n'), start=1):
        line = raw.strip(' \t')
        if not line or line[0] in ';#':
            continue
        if line.startswith('[') and line.endswith(']'):
            parts = line[1:-1].split('.')
            if not all(NAME.fullmatch(part) for part in parts):
                raise IniError(number, f'nome di sezione non valido {line}')
            current = root
            for part in parts:
                existing = current.setdefault(part, {})
                if not isinstance(existing, dict):
                    raise IniError(number, f'{part} è già una chiave')
                current = existing
            continue
        if '=' not in line:
            raise IniError(number, 'riga senza "="')
        key, value = (piece.strip(' \t') for piece in line.split('=', 1))
        if not NAME.fullmatch(key):
            raise IniError(number, f'chiave non valida {key!r}')
        value = quoted(value, number) if value.startswith('"') else plain(value)
        if key not in current:
            current[key] = value
        elif isinstance(current[key], dict):
            raise IniError(number, f'{key} è già una sezione')
        elif isinstance(current[key], list):
            current[key].append(value)
        else:
            current[key] = [current[key], value]
    return root


def main():
    if len(sys.argv) != 2:
        print('uso: python3 ini2json.py config.ini', file=sys.stderr)
        return 2
    with open(sys.argv[1], encoding='utf-8') as handle:
        source = handle.read()
    try:
        result = convert(source)
    except IniError as error:
        print(error, file=sys.stderr)
        return 1
    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
