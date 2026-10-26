# DEFECT: kelvin offset taken as 273 instead of 273.15.
"""Filtro di conversione unità: legge `<valore> <unità> in <unità>` da stdin, una richiesta per riga."""
import re
import sys

# Fattore verso l'unità base della grandezza (m per le lunghezze, kg per le masse).
LINEAR = {
    'mm': ('lunghezza', 0.001), 'cm': ('lunghezza', 0.01), 'm': ('lunghezza', 1.0),
    'km': ('lunghezza', 1000.0), 'in': ('lunghezza', 0.0254), 'ft': ('lunghezza', 0.3048),
    'yd': ('lunghezza', 0.9144), 'mi': ('lunghezza', 1609.344),
    'mg': ('massa', 1e-6), 'g': ('massa', 0.001), 'kg': ('massa', 1.0), 't': ('massa', 1000.0),
    'oz': ('massa', 0.028349523125), 'lb': ('massa', 0.45359237),
}
# Temperature: (scala, zero) tali che celsius = (valore - zero) * scala ... espresso come funzioni.
TO_CELSIUS = {
    'C': lambda x: x, '°C': lambda x: x,
    'F': lambda x: (x - 32.0) * 5.0 / 9.0, '°F': lambda x: (x - 32.0) * 5.0 / 9.0,
    'K': lambda x: x - 273,
}
FROM_CELSIUS = {
    'C': lambda c: c, '°C': lambda c: c,
    'F': lambda c: c * 9.0 / 5.0 + 32.0, '°F': lambda c: c * 9.0 / 5.0 + 32.0,
    'K': lambda c: c + 273,
}
NUMBER = re.compile(r'^[+-]?(\d+([.,]\d*)?|[.,]\d+)$')


class ConversionError(ValueError):
    pass


def quantity(unit):
    if unit in LINEAR:
        return LINEAR[unit][0]
    if unit in TO_CELSIUS:
        return 'temperatura'
    raise ConversionError(f'unità sconosciuta: {unit}')


def convert(value, source, target):
    kind_source, kind_target = quantity(source), quantity(target)
    if kind_source != kind_target:
        raise ConversionError(f'unità incompatibili: {source} e {target}')
    if kind_source == 'temperatura':
        return FROM_CELSIUS[target](TO_CELSIUS[source](value))
    return value * LINEAR[source][1] / LINEAR[target][1]


def parse_value(text):
    if not NUMBER.match(text):
        raise ConversionError(f'valore non numerico: {text}')
    return float(text.replace(',', '.'))


def process_line(line):
    parts = line.split()
    if len(parts) != 4 or parts[2] != 'in':
        raise ConversionError(f'riga non valida: {line.strip()}')
    value = parse_value(parts[0])
    result = convert(value, parts[1], parts[3])
    return f'{result:.4f} {parts[3]}'


def main():
    failed = False
    out = []
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            out.append(process_line(line))
        except ConversionError as error:
            out.append(f'errore: {error}')
            failed = True
    sys.stdout.write(''.join(text + '\n' for text in out))
    return 2 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
