# Defect: a GGA with fix quality 0 (no fix) is not skipped and gets printed as a position.
"""Decodifica frasi NMEA 0183 $GPGGA e $GPRMC: python gps.py <file>"""
import re
import sys

SENTENCE = re.compile(r'^\$([^*$]*)\*([0-9A-Fa-f]{2})$')
KNOT_KMH = 1.852


def checksum(body):
    value = 0
    for ch in body:
        value ^= ord(ch)
    return value


def parse(line):
    """Restituisce il corpo se la frase è ben formata e il checksum torna, altrimenti None."""
    match = SENTENCE.match(line)
    if not match or checksum(match.group(1)) != int(match.group(2), 16):
        return None
    return match.group(1)


def coordinate(value, hemisphere, degree_digits):
    degrees = int(value[:degree_digits])
    minutes = float(value[degree_digits:])
    result = degrees + minutes / 60
    return -result if hemisphere in ('S', 'W') else result


def clock(value):
    return f'{value[0:2]}:{value[2:4]}:{value[4:6]}'


def position(fields, lat, lon):
    return (f'{coordinate(fields[lat], fields[lat + 1], 2):.6f} '
            f'{coordinate(fields[lon], fields[lon + 1], 3):.6f}')


def decode(body):
    """Riga da stampare per un fix valido, None per frasi da ignorare."""
    fields = body.split(',')
    kind = fields[0]
    try:
        if kind == 'GPGGA':
            if fields[6] == '':
                return None
            return (f'GGA {clock(fields[1])} {position(fields, 2, 4)} '
                    f'sat {int(fields[7])} alt {float(fields[9]):.1f}')
        if kind == 'GPRMC':
            if fields[2] != 'A':
                return None
            return f'RMC {clock(fields[1])} {position(fields, 3, 5)} vel {float(fields[7]) * KNOT_KMH:.2f}'
    except (IndexError, ValueError):
        return None
    return None


def main(argv):
    if len(argv) != 2:
        print('uso: python gps.py <file>', file=sys.stderr)
        return 2
    try:
        with open(argv[1], encoding='ascii', errors='replace') as handle:
            lines = handle.read().splitlines()
    except OSError as error:
        print(f'errore: {error}', file=sys.stderr)
        return 2
    valid = bad = ignored = 0
    out = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        body = parse(line)
        if body is None:
            bad += 1
            continue
        text = decode(body)
        if text is None:
            ignored += 1
        else:
            valid += 1
            out.append(text)
    out.append(f'validi {valid}, checksum errati {bad}, ignorati {ignored}')
    print('\n'.join(out))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
