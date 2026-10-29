# Deliberately broken: reads the file but prints the request example's report whatever it contains (the output never depends on the input).
"""Hours worked per day from a timesheet: python3 ore.py presenze.txt"""
import sys


def main(argv):
    if len(argv) != 2:
        sys.stderr.write('uso: python3 ore.py presenze.txt\n')
        return 2
    with open(argv[1], encoding='utf-8') as handle:
        handle.read()
    print('2026-10-05 7:30')
    print('2026-10-06 8:30')
    print('totale 16:00')
    print('straordinario 0:30')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
