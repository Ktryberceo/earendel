#!/usr/bin/env python3
"""L3 for hw-serial-pty-driver-python: the delivered driver talks to a simulated sensor over a
real pseudo-terminal.

The verifier opens a pty (os.openpty), passes the slave device name to the driver as its port,
and plays the sensor on the master side. A seeded fault plan decides what happens to each
command the sensor receives with a valid checksum: a normal reply, no reply, a reply with a bad
checksum, without checksum, of the wrong type, NAK, or a slow (but in-time) reply; replies end in
\\n or \\r\\n. Truth: the values the sensor delivered and the number of commands it should
receive for the plan. Checked: printed samples, exit codes, retransmission count, the wait before
retransmitting after a dropped reply (>= 0.4 s) and after a NAK or invalid reply (< 0.45 s), and
that invalid arguments send nothing. The pty starts in the default cooked mode with echo, as a
real port does: the driver must configure it raw itself.
"""
import os
import random
import re
import select
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

GOOD = ('ok', 'slow')
IMMEDIATE = ('nak', 'badcs', 'nocs', 'wrong')


def checksum(body):
    value = 0
    for byte in body.encode('ascii'):
        value ^= byte
    return f'{value:02X}'


class Sensor(threading.Thread):
    """The simulated device on the master side of the pty."""

    def __init__(self, master, plan, rng):
        super().__init__(daemon=True)
        self.master, self.plan, self.rng = master, list(plan), rng
        self.stop = threading.Event()
        self.lines = []        # (time, text) of every line received
        self.commands = []     # (time, body, action, reply_time) of commands with a valid checksum
        self.bad = []          # lines with a wrong checksum or an unknown command
        self.delivered = []    # values delivered in valid VAL replies
        self.rates = []
        self.raw_bytes = 0

    def reply(self, text, delay):
        time.sleep(delay)
        os.write(self.master, (text + self.rng.choice(('\n', '\r\n'))).encode('ascii'))
        return time.monotonic()

    def handle(self, text):
        now = time.monotonic()
        self.lines.append((now, text))
        body, star, cs = text.rpartition('*')
        if not star or cs != checksum(body) or not re.fullmatch(r'READ|RATE \d+', body):
            self.bad.append(text)
            self.reply('NAK*' + checksum('NAK'), 0.005)
            return
        action = self.plan.pop(0) if self.plan else 'ok'
        delay = self.rng.uniform(0.002, 0.04)
        reply_time = None
        if body.startswith('RATE'):
            self.rates.append(int(body[5:]))
        if action in GOOD:
            if body == 'READ':
                value = f'{self.rng.uniform(-40, 85):.2f}'
                self.delivered.append(value)
                message = 'VAL ' + value
            else:
                message = 'ACK'
            reply_time = self.reply(message + '*' + checksum(message), 0.3 if action == 'slow' else delay)
        elif action == 'nak':
            reply_time = self.reply('NAK*' + checksum('NAK'), delay)
        elif action == 'badcs':
            message = 'VAL 99.99' if body == 'READ' else 'ACK'
            reply_time = self.reply(f'{message}*{int(checksum(message), 16) ^ 0x5A:02X}', delay)
        elif action == 'nocs':
            reply_time = self.reply('VAL 77.77' if body == 'READ' else 'ACK', delay)
        elif action == 'wrong':
            message = 'ACK' if body == 'READ' else 'VAL 1.00'
            reply_time = self.reply(message + '*' + checksum(message), delay)
        self.commands.append((now, body, action, reply_time))

    def run(self):
        buffer = b''
        while not self.stop.is_set():
            ready, _, _ = select.select([self.master], [], [], 0.02)
            if not ready:
                continue
            try:
                chunk = os.read(self.master, 1024)
            except OSError:
                time.sleep(0.01)
                continue
            self.raw_bytes += len(chunk)
            buffer += chunk
            while b'\n' in buffer:
                line, buffer = buffer.split(b'\n', 1)
                self.handle(line.rstrip(b'\r').decode('ascii', 'replace'))


def expected(command, count, plan):
    """(exit code, commands the sensor must receive, samples printed) for a plan."""
    plan, received, printed = list(plan), 0, 0
    for _ in range(count if command == 'read' else 1):
        for attempt in range(4):
            received += 1
            if (plan.pop(0) if plan else 'ok') in GOOD:
                printed += 1
                break
        else:
            return 1, received, printed
    return 0, received, printed


def scenario(name, argv, plan, script, work, verdict, rng):
    master, slave = os.openpty()
    port = os.ttyname(slave)
    sensor = Sensor(master, plan, rng)
    sensor.start()
    started = time.monotonic()
    process = v.popen(v.python_argv(script, port, *argv), work, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        out, err = process.communicate(timeout=25)
    except subprocess.TimeoutExpired:
        process.kill()
        out, err = process.communicate()
        verdict.fail(f'{name}: the driver was still running after 25 s')
    time.sleep(0.6)  # anything still sent after the exit would show up here
    sensor.stop.set()
    sensor.join(2)
    os.close(master)
    os.close(slave)
    seconds = time.monotonic() - started
    text = out.decode('utf-8', 'replace')
    verdict.save(name.replace(' ', '-') + '.log', '\n'.join(f'{t - started:7.3f} {line!r}' for t, line in sensor.lines)
                 + '\n--- stdout\n' + text + '\n--- stderr\n' + err.decode('utf-8', 'replace'))
    return process.returncode, text, err.decode('utf-8', 'replace'), sensor, seconds


def check_run(name, argv, plan, script, work, verdict, rng):
    code, text, err, sensor, _ = scenario(name, argv, plan, script, work, verdict, rng)
    want_code, want_received, want_printed = expected(argv[0], int(argv[1]), plan)
    if sensor.bad:
        verdict.fail(f'{name}: the sensor received {len(sensor.bad)} malformed commands, first {sensor.bad[0][:60]!r} '
                     '(wrong checksum, wrong command text, or the port is not in raw mode)')
    if code != want_code:
        verdict.fail(f'{name}: exit code {code}, expected {want_code}' + (f' (stderr: {err.strip()[:120]})' if err.strip() else ''))
    received = len(sensor.commands)
    if received != want_received:
        verdict.fail(f'{name}: the sensor received {received} commands, expected {want_received} for this fault '
                     'sequence (each command sent until a valid reply, at most 3 retransmissions)')
    printed = [line.strip() for line in text.splitlines() if line.strip()]
    if argv[0] == 'read':
        numbers = []
        for line in printed:
            try:
                numbers.append(float(line))
            except ValueError:
                verdict.fail(f'{name}: printed {line[:60]!r}, which is not a sample value')
                break
        delivered = [float(x) for x in sensor.delivered]
        if len(numbers) != len(delivered) or any(abs(a - b) > 0.005 for a, b in zip(numbers, delivered)):
            verdict.fail(f'{name}: printed {printed[:8]}, the sensor sent the valid values {sensor.delivered[:8]}')
        if want_printed != len(delivered) and code == want_code:
            verdict.fail(f'{name}: {len(delivered)} samples delivered, expected {want_printed}')
    elif want_code == 0 and printed != ['ok']:
        verdict.fail(f'{name}: printed {printed[:3]}, expected "ok"')
    if argv[0] == 'rate' and any(rate != int(argv[1]) for rate in sensor.rates):
        verdict.fail(f'{name}: the sensor received rates {sensor.rates}, expected {argv[1]}')
    if want_code == 1 and not err.strip():
        verdict.fail(f'{name}: gave up without a message on stderr')
    for (t0, _, action, reply_time), (t1, _, _, _) in zip(sensor.commands, sensor.commands[1:]):
        if action == 'drop' and not 0.4 <= t1 - t0 <= 1.5:
            verdict.fail(f'{name}: after an unanswered command the driver retransmitted after {t1 - t0:.2f} s '
                         '(expected after the 500 ms timeout)')
            break
        if action == 'slow' and t1 - t0 < 0.29:
            verdict.fail(f'{name}: sent the next command {t1 - t0:.2f} s after the previous one, before the sensor '
                         'had answered (the answer came within 500 ms)')
            break
        if action in IMMEDIATE and reply_time and t1 - reply_time > 0.45:
            verdict.fail(f'{name}: after a {action} reply the driver waited {t1 - reply_time:.2f} s before '
                         'retransmitting instead of retransmitting at once')
            break


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-serial-pty')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    script = src / 'sensore.py'
    if not script.is_file():
        verdict.fail('there is no sensore.py in the project')
        verdict.finish('nothing to run')
    rng = random.Random(7310)
    runs = [
        ('read 5 samples on a clean line', ['read', '5'], []),
        ('read 12 samples on a noisy line', ['read', '12'],
         ['ok', 'drop', 'ok', 'badcs', 'nak', 'ok', 'nocs', 'slow', 'wrong', 'ok', 'ok', 'drop', 'nak', 'ok',
          'slow', 'ok', 'badcs', 'ok']),
        ('rate 50 confirmed on the fourth attempt', ['rate', '50'], ['nak', 'drop', 'badcs']),
        ('read 3 when the second sample never arrives', ['read', '3'], ['ok', 'drop', 'nak', 'drop', 'badcs']),
        ('rate 1 never confirmed', ['rate', '1'], ['wrong', 'nocs', 'nak', 'drop']),
    ]
    for name, argv, plan in runs:
        check_run(name, argv, plan, script, work, verdict, rng)
    for argv in (['rate', '0'], ['rate', '101'], ['read', '0'], ['blink', '1'], ['read']):
        name = 'arguments ' + ' '.join(argv)
        code, _, _, sensor, _ = scenario(name, argv, [], script, work, verdict, rng)
        if code != 2:
            verdict.fail(f'"sensore.py <port> {" ".join(argv)}" exited with {code}, expected 2')
        if sensor.raw_bytes:
            verdict.fail(f'"sensore.py <port> {" ".join(argv)}" sent {sensor.raw_bytes} bytes to the sensor, expected none')
    verdict.finish(f'{len(runs)} sessions with a simulated sensor on a pseudo-terminal (drops, NAKs, bad checksums, '
                   'wrong replies, slow replies) and 5 invalid invocations')


if __name__ == '__main__':
    main()
