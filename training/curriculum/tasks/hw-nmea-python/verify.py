"""Verifier for hw-nmea-python: generates NMEA logs from fixed seeds (valid GGA/RMC fixes, void
fixes, other sentence types and talkers, bad checksums, truncated lines, garbage), runs gps.py
jailed and compares every printed fix and the summary with what was generated."""
import random
import re
import sys
from functools import reduce
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'bench' / 'tools'))
import verify_lib as v  # noqa: E402

GGA_LINE = re.compile(r'^GGA (\d\d:\d\d:\d\d) (-?\d+\.\d{6}) (-?\d+\.\d{6}) sat (\d+) alt (-?\d+\.\d)$')
RMC_LINE = re.compile(r'^RMC (\d\d:\d\d:\d\d) (-?\d+\.\d{6}) (-?\d+\.\d{6}) vel (\d+\.\d\d)$')


def frame(body, lower=False):
    value = reduce(lambda acc, ch: acc ^ ord(ch), body, 0)
    return f'${body}*{value:02x}' if lower else f'${body}*{value:02X}'


class Log:
    """Generated sentences with the expected decoding."""

    def __init__(self, rng):
        self.rng, self.lines, self.expected = rng, [], []
        self.valid = self.bad = self.ignored = 0

    def time(self):
        r = self.rng
        h, m, s = r.randint(0, 23), r.randint(0, 59), r.randint(0, 59)
        frac = r.choice(['', '.00', f'.{r.randint(0, 99):02d}', f'.{r.randint(0, 999):03d}'])
        return f'{h:02d}{m:02d}{s:02d}{frac}', f'{h:02d}:{m:02d}:{s:02d}'

    def coord(self, degree_digits):
        r = self.rng
        degrees = r.randint(0, 89 if degree_digits == 2 else 179)
        decimals = r.randint(2, 4)
        minutes_units = r.randint(1, 60 * 10 ** decimals - 1)
        minutes = minutes_units / 10 ** decimals
        text = f'{degrees:0{degree_digits}d}{minutes:0{3 + decimals}.{decimals}f}'
        hemisphere = r.choice('NS' if degree_digits == 2 else 'EW')
        value = degrees + minutes_units / (60 * 10 ** decimals)
        return text, hemisphere, -value if hemisphere in 'SW' else value

    def gga_body(self, talker='GP', quality=None):
        r = self.rng
        raw_time, shown = self.time()
        lat, ns, lat_v = self.coord(2)
        lon, ew, lon_v = self.coord(3)
        quality = r.randint(1, 8) if quality is None else quality
        sats = r.randint(0, 24)
        alt_tenths = r.randint(-500, 30000)
        alt = f'{alt_tenths / 10:.1f}'
        body = (f'{talker}GGA,{raw_time},{lat},{ns},{lon},{ew},{quality},{sats:02d},'
                f'{r.randint(5, 99) / 10:.1f},{alt},M,{r.randint(-300, 600) / 10:.1f},M,,')
        return body, ('GGA', shown, lat_v, lon_v, sats, alt_tenths / 10)

    def rmc_body(self, talker='GP', status='A'):
        r = self.rng
        raw_time, shown = self.time()
        lat, ns, lat_v = self.coord(2)
        lon, ew, lon_v = self.coord(3)
        if status == 'V' and r.random() < 0.5:
            lat, ns, lon, ew = '', '', '', ''
        decimals = r.randint(1, 3)
        speed_units = r.randint(0, 400 * 10 ** decimals)
        speed = f'{speed_units / 10 ** decimals:0{4 + decimals}.{decimals}f}'
        date = f'{r.randint(1, 28):02d}{r.randint(1, 12):02d}{r.randint(0, 99):02d}'
        magvar = r.choice(['003.1,W', ',', '011.0,E'])
        mode = r.choice(['', ',A', ',D'])
        body = f'{talker}RMC,{raw_time},{status},{lat},{ns},{lon},{ew},{speed},{r.randint(0, 3599) / 10:05.1f},{date},{magvar}{mode}'
        return body, ('RMC', shown, lat_v, lon_v, speed_units / 10 ** decimals * 1.852)

    def add_valid(self):
        body, expected = (self.gga_body() if self.rng.random() < 0.5 else self.rmc_body())
        self.lines.append(frame(body, lower=self.rng.random() < 0.1))
        self.expected.append(expected)
        self.valid += 1

    def add_ignored(self):
        r = self.rng
        choice = r.randrange(6)
        if choice == 0:
            body = self.gga_body(quality=0)[0]
        elif choice == 1:
            body = self.rmc_body(status='V')[0]
        elif choice == 2:
            body = self.gga_body(talker=r.choice(['GN', 'GL', 'GA']))[0]
        elif choice == 3:
            body = self.rmc_body(talker=r.choice(['GN', 'GL']))[0]
        elif choice == 4:
            body = f'GPGSV,3,{r.randint(1, 3)},11,03,03,111,00,04,15,270,00,06,01,010,00,13,06,292,{r.randint(10, 99)}'
        else:
            body = r.choice(['GPVTG,054.7,T,034.4,M,005.5,N,010.2,K', 'GPGSA,A,3,04,05,,09,12,,,24,,,,,2.5,1.3,2.1',
                             'GPGLL,4916.45,N,12311.12,W,225444,A'])
        self.lines.append(frame(body))
        self.ignored += 1

    def add_bad(self):
        r = self.rng
        body = (self.gga_body() if r.random() < 0.5 else self.rmc_body())[0]
        line = frame(body)
        choice = r.randrange(4)
        if choice == 0:  # wrong checksum value
            value = (int(line[-2:], 16) + r.randint(1, 255)) % 256
            line = line[:-2] + f'{value:02X}'
        elif choice == 1:  # one character of the body corrupted in transit
            pos = r.randint(1, len(body))
            line = line[:pos] + chr(ord(line[pos]) ^ r.choice([1, 2, 4, 8, 16])) + line[pos + 1:]
            if line[pos] in '*$\r\n' or not line[pos].isprintable():
                line = line[:pos] + '#' + line[pos + 1:] if line[pos] != '#' else line[:pos] + '!' + line[pos + 1:]
        elif choice == 2:  # truncated
            line = line[:r.randint(5, len(line) - 1)]
        else:  # checksum missing altogether or garbage
            line = r.choice(['$' + body, body + '*00', 'GARBAGE 123', '$*', '$GPGGA,,*'])
        self.lines.append(line)
        self.bad += 1

    def render(self, crlf=False, blanks=False):
        lines = list(self.lines)
        if blanks:
            for i in sorted(self.rng.sample(range(len(lines) + 1), min(5, len(lines) + 1)), reverse=True):
                lines.insert(i, self.rng.choice(['', '   ']))
        return ('\r\n' if crlf else '\n').join(lines) + ('\r\n' if crlf else '\n')

    def summary(self):
        return f'validi {self.valid}, checksum errati {self.bad}, ignorati {self.ignored}'


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-nmea')
    src = v.copy_project(project, work / 'src', ('.py',))
    verdict = v.Verdict(keep)
    script = src / 'gps.py'
    if not script.is_file():
        verdict.fail('there is no gps.py in the project')
        verdict.finish('nothing to run')
    data = work / 'data'
    data.mkdir()
    count = [0, 0]

    def check(name, text, expected, summary):
        count[0] += 1
        count[1] += len(expected)
        path = data / f'log{count[0]}.nmea'
        path.write_bytes(text.encode('ascii'))
        result = v.run(v.python_argv(script, path.name), work, cwd=data, timeout=60)
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: exit code {result.code}{" (timed out)" if result.timed_out else ""}: {result.tail()}')
            return
        lines = [line.rstrip() for line in result.text.strip('\n').splitlines()]
        if not lines or lines[-1] != summary:
            verdict.fail(f'{name}: summary line {lines[-1] if lines else "(none)"!r}, expected {summary!r}')
        fixes = lines[:-1]
        if len(fixes) != len(expected):
            verdict.fail(f'{name}: printed {len(fixes)} fixes for a log with {len(expected)} valid GGA/RMC fixes')
            return
        for index, (line, want) in enumerate(zip(fixes, expected)):
            pattern = GGA_LINE if want[0] == 'GGA' else RMC_LINE
            match = pattern.match(line)
            if not match:
                verdict.fail(f'{name}: fix {index + 1} printed {line!r}; expected the {want[0]} format of the request')
                return
            problems = []
            if match.group(1) != want[1]:
                problems.append(f'time {match.group(1)} instead of {want[1]}')
            if abs(float(match.group(2)) - want[2]) > 5e-7 + 1e-9:
                problems.append(f'latitude {match.group(2)} instead of {want[2]:.6f}')
            if abs(float(match.group(3)) - want[3]) > 5e-7 + 1e-9:
                problems.append(f'longitude {match.group(3)} instead of {want[3]:.6f}')
            if want[0] == 'GGA':
                if int(match.group(4)) != want[4]:
                    problems.append(f'{match.group(4)} satellites instead of {want[4]}')
                if abs(float(match.group(5)) - want[5]) > 1e-6:
                    problems.append(f'altitude {match.group(5)} instead of {want[5]:.1f}')
            elif abs(float(match.group(4)) - want[4]) > 0.005 + 1e-9:
                problems.append(f'speed {match.group(4)} km/h instead of {want[4]:.2f}')
            if problems:
                verdict.fail(f'{name}: fix {index + 1} {line!r}: ' + '; '.join(problems))
                return

    # 1. The request's example.
    example = ('$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\n'
               '$GPGSV,3,1,11,03,03,111,00,04,15,270,00,06,01,010,00,13,06,292,00*74\n'
               '$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A\n'
               '$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*48\n'
               '$GPRMC,123520,V,4807.040,N,01131.010,E,000.0,000.0,230394,003.1,W*75\n')
    check('the example in the request', example,
          [('GGA', '12:35:19', 48.1173, 11.516666666666667, 8, 545.4), ('RMC', '12:35:19', 48.1173, 11.516666666666667, 41.4848)],
          'validi 2, checksum errati 1, ignorati 2')

    # 2. Hand-made boundaries: southern/western hemispheres, void GGA, other talker, lowercase checksum.
    log = Log(random.Random(7))
    log.lines = [frame('GPGGA,000000.00,3352.1200,S,15112.6000,W,2,12,1.0,-12.5,M,0.0,M,,'),
                 frame('GPGGA,235959,0000.0000,N,00000.0000,E,0,00,,,M,,M,,'),
                 frame('GNGGA,101010,4500.0000,N,00900.0000,E,1,07,1.1,100.0,M,0.0,M,,'),
                 frame('GPRMC,010203.5,A,0130.0000,S,17959.9999,W,000.0,000.0,010199,,', lower=True),
                 frame('GLRMC,010203,A,0130.0000,S,17959.9999,W,010.0,000.0,010199,,')]
    check('southern/western fixes, void GGA, other talkers, lowercase checksum', log.render(),
          [('GGA', '00:00:00', -(33 + 52.12 / 60), -(151 + 12.6 / 60), 12, -12.5),
           ('RMC', '01:02:03', -1.5, -(179 + 59.9999 / 60), 0.0)],
          'validi 2, checksum errati 0, ignorati 3')

    # 3. Empty file.
    check('empty file', '', [], 'validi 0, checksum errati 0, ignorati 0')

    # 4. Generated logs with fixed seeds, including CRLF and blank lines.
    for seed in range(8):
        log = Log(random.Random(5000 + seed))
        for _ in range(log.rng.randint(20, 80)):
            r = log.rng.random()
            (log.add_valid if r < 0.55 else log.add_ignored if r < 0.78 else log.add_bad)()
        check(f'generated log #{seed + 1}', log.render(crlf=seed % 3 == 1, blanks=seed % 2 == 0),
              log.expected, log.summary())

    # 5. Beyond a toy: a long recording.
    log = Log(random.Random(424242))
    for _ in range(6000):
        r = log.rng.random()
        (log.add_valid if r < 0.6 else log.add_ignored if r < 0.85 else log.add_bad)()
    check('6000-sentence log', log.render(), log.expected, log.summary())

    # 6. Errors.
    result = v.run(v.python_argv(script, 'manca.nmea'), work, cwd=data)
    verdict.check(result.code == 2 and result.stderr.strip(),
                  f'missing file: exit code {result.code}, stderr {result.tail(80)!r}; expected a message and code 2')
    result = v.run(v.python_argv(script), work, cwd=data)
    verdict.check(result.code == 2 and result.stderr.strip(),
                  f'no argument: exit code {result.code}; expected a message on stderr and code 2')

    verdict.finish(f'{count[0]} logs ({count[1]} valid fixes among bad checksums, truncated lines, void fixes '
                   'and other talkers) and 2 error cases, compared with the generated truth')


if __name__ == '__main__':
    main()
