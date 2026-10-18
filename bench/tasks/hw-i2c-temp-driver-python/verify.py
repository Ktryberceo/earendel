#!/usr/bin/env python3
"""L2 for hw-i2c-temp-driver-python: the delivered TS12 driver against a mock I2C sensor.

The driver runs jailed inside a small harness. Its bus object forwards every
read_byte_data/write_byte_data over a pipe to this process, where a register-exact TS12 model
answers: conversion delays from 2 to 150 ms, RDY, TEMP registers that keep the previous result
during a conversion, continuous mode at power-on, read-only and reserved bits, comparator ALERT
with hysteresis, OSError at a wrong address, and a conversion that never finishes. Register
state, timing and violations are observed here, outside the model's process; only the driver's
return values come back from the jail.
"""
import json
import math
import os
import select
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

OS, RDY, SD, POL, TM, ALERT, RESERVED = 0x80, 0x40, 0x20, 0x10, 0x08, 0x01, 0x06
CALL_TIMEOUT_S = 10

HARNESS = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1])
incoming = os.fdopen(int(sys.argv[2]), 'r')
outgoing = os.fdopen(int(sys.argv[3]), 'w')

def send(message):
    outgoing.write(json.dumps(message) + '\n')
    outgoing.flush()

def receive():
    line = incoming.readline()
    if not line:
        sys.exit(0)
    return json.loads(line)

class Bus:
    def _ask(self, message):
        send(message)
        reply = receive()
        if 'error' in reply:
            raise OSError(121, 'Remote I/O error')
        return reply.get('value')

    def read_byte_data(self, addr, reg):
        return self._ask({'bus': 'r', 'addr': addr, 'reg': reg})

    def write_byte_data(self, addr, reg, value):
        self._ask({'bus': 'w', 'addr': addr, 'reg': reg, 'value': value})

def plain(value):
    if isinstance(value, tuple):
        return [plain(x) for x in value]
    if isinstance(value, (bool, int, float, str, list)) or value is None:
        return value
    try:
        return float(value)
    except Exception:
        return repr(value)

try:
    import ts12
except BaseException as error:
    send({'import_error': f'{type(error).__name__}: {error}'[:300]})
    sys.exit(0)
send({'ready': True})
sensor = None
while True:
    call = receive()
    try:
        if call['call'] == 'init':
            sensor = ts12.TS12(Bus(), **call.get('kwargs', {}))
            result = None
        else:
            result = getattr(sensor, call['call'])(*call.get('args', []))
        send({'result': plain(result)})
    except BaseException as error:
        send({'raised': [c.__name__ for c in type(error).__mro__], 'message': str(error)[:200]})
'''


def raw12(celsius):
    return round(celsius / 0.0625) & 0xFFF


def celsius(raw):
    return (raw - 0x1000 if raw & 0x800 else raw) * 0.0625


class TS12Model:
    def __init__(self, address=0x48, chip=0xA7, config=0):
        self.address, self.chip = address, chip
        self.sd, self.pol, self.tm = bool(config & SD), bool(config & POL), bool(config & TM)
        self.rdy, self.alert = False, False
        self.temp = raw12(21.0)
        self.tlow, self.thigh = raw12(75.0), raw12(80.0)
        self.now_c = 21.0                  # the physical temperature the next conversion measures
        self.delays = []                   # delay of each next one-shot conversion (inf = stuck)
        self.conversion_end = None
        self.last_continuous = time.monotonic()
        self.conversions = 0
        self.started = 0
        self.temp_reads_ready = 0
        self.violations = []

    def _complete(self):
        self.temp = raw12(self.now_c)
        self.rdy = True
        self.conversions += 1
        value = celsius(self.temp)
        if value >= celsius(self.thigh):
            self.alert = True
        elif value < celsius(self.tlow):
            self.alert = False

    def _tick(self):
        now = time.monotonic()
        if self.conversion_end is not None and now >= self.conversion_end:
            self.conversion_end = None
            self._complete()
        if not self.sd and now - self.last_continuous >= 0.1:
            self.last_continuous = now
            self._complete()

    def config(self):
        return (RDY if self.rdy else 0) | (SD if self.sd else 0) | (POL if self.pol else 0) | \
               (TM if self.tm else 0) | (ALERT if self.alert else 0)

    def read(self, register):
        self._tick()
        if register in (0x00, 0x01):
            if self.conversion_end is not None:
                self.violations.append(f'read TEMP register 0x{register:02X} while a conversion was still running')
            else:
                self.temp_reads_ready += 1
            return self.temp >> 4 if register == 0 else (self.temp & 0xF) << 4
        if register == 0x02:
            return self.config()
        if register in (0x03, 0x05):
            return (self.tlow if register == 3 else self.thigh) >> 4
        if register in (0x04, 0x06):
            return ((self.tlow if register == 4 else self.thigh) & 0xF) << 4
        if register == 0x0F:
            return self.chip
        raise OSError(f'register 0x{register:02X}')

    def write(self, register, value):
        self._tick()
        if register in (0x00, 0x01, 0x0F):
            self.violations.append(f'wrote 0x{value:02X} into read-only register 0x{register:02X}')
            return
        if register == 0x02:
            if value & RESERVED:
                self.violations.append(f'wrote 1 into reserved CONFIG bits (value 0x{value:02X})')
            self.sd, self.pol, self.tm = bool(value & SD), bool(value & POL), bool(value & TM)
            if value & OS and self.sd:
                delay = self.delays.pop(0) if self.delays else 0.02
                self.conversion_end = time.monotonic() + delay if math.isfinite(delay) else math.inf
                self.rdy = False
                self.started += 1
            return
        if register in (0x03, 0x04, 0x05, 0x06):
            current = self.tlow if register in (3, 4) else self.thigh
            new = ((value << 4) | (current & 0xF)) if register in (3, 5) else ((current & 0xFF0) | (value >> 4))
            if register in (3, 4):
                self.tlow = new
            else:
                self.thigh = new
            return
        raise OSError(f'register 0x{register:02X}')


class Session:
    """The jailed harness plus the model it talks to."""

    def __init__(self, src, work, verdict):
        self.verdict, self.models = verdict, []
        self.model = TS12Model()
        self.tools = Path(tempfile.mkdtemp(prefix='ts12-harness-'))
        harness = self.tools / 'harness.py'
        harness.write_text(HARNESS)
        to_child_r, self.to_child = os.pipe()
        self.from_child, from_child_w = os.pipe()
        self.process = v.popen(v.python_argv(harness, src, to_child_r, from_child_w), work,
                               pass_fds=(to_child_r, from_child_w), stdout=open(os.devnull, 'wb'),
                               stderr=open(work / 'harness-stderr.txt', 'wb'))
        os.close(to_child_r)
        os.close(from_child_w)
        self.reader = os.fdopen(self.from_child, 'r')
        self.writer = os.fdopen(self.to_child, 'w')
        self.accesses = []
        first = self._receive()
        if first is None or 'ready' not in first:
            detail = (first or {}).get('import_error') or (work / 'harness-stderr.txt').read_text()[-300:]
            verdict.fail(f'import ts12 failed: {detail}')
            self.close()
            verdict.finish('the module does not import')

    @property
    def model(self):
        return self.models[-1]

    @model.setter
    def model(self, value):
        self.models.append(value)

    def _receive(self):
        ready, _, _ = select.select([self.reader], [], [], CALL_TIMEOUT_S)
        if not ready:
            return None
        line = self.reader.readline()
        return json.loads(line) if line else None

    def _send(self, message):
        self.writer.write(json.dumps(message) + '\n')
        self.writer.flush()

    def call(self, name, *args, **kwargs):
        """(outcome, value, seconds): outcome 'result' or 'raised' (value = class names) or 'hung'."""
        self.accesses = []
        started = time.monotonic()
        self._send({'call': name, 'args': list(args), 'kwargs': kwargs})
        while True:
            message = self._receive()
            if message is None:
                return 'hung', None, time.monotonic() - started
            if 'bus' in message:
                self._serve(message)
                continue
            seconds = time.monotonic() - started
            if 'result' in message:
                return 'result', message['result'], seconds
            return 'raised', message.get('raised', []), seconds

    def _serve(self, message):
        model, addr, reg = self.model, message.get('addr'), message.get('reg')
        self.accesses.append((message['bus'], reg, message.get('value')))
        if addr != model.address or not isinstance(reg, int):
            self._send({'error': 'nack'})
            return
        try:
            if message['bus'] == 'r':
                self._send({'value': model.read(reg)})
            else:
                value = message.get('value')
                if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 255:
                    model.violations.append(f'wrote {value!r} to register 0x{reg:02X}, not a byte')
                    self._send({'ok': True})
                    return
                model.write(reg, value)
                self._send({'ok': True})
        except OSError:
            self._send({'error': 'nack'})

    def writes(self, registers):
        return [a for a in self.accesses if a[0] == 'w' and a[1] in registers]

    def close(self):
        try:
            self.writer.close()
        except OSError:
            pass
        try:
            self.process.wait(5)
        except Exception:
            self.process.kill()
        shutil.rmtree(self.tools, ignore_errors=True)


def run_checks(session, verdict):
    def expect_ok(what, outcome, value):
        if outcome == 'hung':
            verdict.fail(f'{what}: the call did not return within {CALL_TIMEOUT_S} s')
            return False
        if outcome == 'raised':
            verdict.fail(f'{what}: raised {value[0] if value else "an exception"}')
            return False
        return True

    # Wrong chip ID at the default address.
    session.model = TS12Model(chip=0x55)
    outcome, value, _ = session.call('init')
    if not (outcome == 'raised' and 'RuntimeError' in value):
        verdict.fail(f'TS12(bus) on a chip whose ID reads 0x55 {"returned normally" if outcome == "result" else "raised " + str(value[:1])}; '
                     'expected RuntimeError')

    # Default address, power-on state: continuous mode.
    session.model = TS12Model()
    outcome, value, _ = session.call('init')
    if expect_ok('TS12(bus) at the default address 0x48', outcome, value):
        verdict.check(session.model.sd, 'TS12(bus) left the sensor in continuous mode (CONFIG SD = 0)')

    # Address 0x4A, POL=0 and TM=1 configured before; the driver must keep TM.
    session.model = TS12Model(address=0x4A, config=TM)
    outcome, value, _ = session.call('init', address=0x4A)
    if not expect_ok('TS12(bus, address=0x4A)', outcome, value):
        return
    verdict.check(session.model.sd and session.model.tm,
                  'TS12(bus, address=0x4A) changed TM or did not set SD (CONFIG after init '
                  f'0x{session.model.config():02X})')

    readings = [(23.5, 0.005), (-0.0625, 0.15), (-40.125, 0.03), (125.0, 0.09), (-55.0, 0.002), (0.0, 0.12),
                (127.9375, 0.06), (-128.0, 0.01), (0.5, 0.14), (-25.0625, 0.07), (85.3125, 0.11), (-0.5, 0.04)]
    wrong = []
    for temperature, delay in readings:
        model = session.model
        model.now_c, model.delays = temperature, [delay]
        before, ready_reads = model.started, model.temp_reads_ready
        outcome, value, _ = session.call('read_temperature')
        if not expect_ok(f'read_temperature() at {temperature} C', outcome, value):
            continue
        if model.started == before:
            verdict.fail(f'read_temperature() at {temperature} C returned without starting a one-shot conversion (OS)')
        elif model.temp_reads_ready == ready_reads:
            verdict.fail(f'read_temperature() at {temperature} C did not read TEMP_H/TEMP_L after the conversion')
        if not isinstance(value, (int, float)) or isinstance(value, bool) or abs(value - temperature) > 1e-9:
            wrong.append(f'{value!r} at {temperature} C')
    if wrong:
        verdict.fail(f'read_temperature() returned wrong values: {", ".join(wrong[:5])}')
    verdict.check(session.model.tm and session.model.sd,
                  f'after read_temperature() CONFIG was 0x{session.model.config():02X}: TM or SD was changed')

    # POL read-modify-write.
    for active_high in (True, False, True):
        outcome, value, _ = session.call('set_alert_polarity', active_high)
        if expect_ok(f'set_alert_polarity({active_high})', outcome, value):
            m = session.model
            verdict.check(m.pol == active_high and m.tm and m.sd,
                          f'after set_alert_polarity({active_high}) CONFIG was 0x{m.config():02X} '
                          f'(expected POL={int(active_high)} with TM and SD unchanged)')
    session.model.delays = [0.03]
    session.model.now_c = 19.75
    outcome, value, _ = session.call('read_temperature')
    if expect_ok('read_temperature() after set_alert_polarity(True)', outcome, value):
        verdict.check(session.model.pol, 'read_temperature() cleared the POL bit set by set_alert_polarity(True)')

    # Thresholds: rounding, registers, read back.
    for low, high, want_low, want_high in ((-10.5, 30.27, -10.5, 30.25), (-55.97, -0.04, -56.0, -0.0625),
                                           (-128.0, 127.9375, -128.0, 127.9375), (25.0, 30.0, 25.0, 30.0)):
        outcome, value, _ = session.call('set_thresholds', low, high)
        if not expect_ok(f'set_thresholds({low}, {high})', outcome, value):
            continue
        m = session.model
        if (m.tlow, m.thigh) != (raw12(want_low), raw12(want_high)):
            verdict.fail(f'set_thresholds({low}, {high}) left TLOW/THIGH = 0x{m.tlow:03X}/0x{m.thigh:03X}, '
                         f'expected 0x{raw12(want_low):03X}/0x{raw12(want_high):03X} ({want_low}, {want_high} C)')
        outcome, value, _ = session.call('get_thresholds')
        if expect_ok('get_thresholds()', outcome, value):
            if not (isinstance(value, list) and len(value) == 2 and all(isinstance(x, (int, float)) for x in value)
                    and abs(value[0] - want_low) < 1e-9 and abs(value[1] - want_high) < 1e-9):
                verdict.fail(f'get_thresholds() returned {value!r} after set_thresholds({low}, {high}); '
                             f'expected ({want_low}, {want_high})')
    for low, high in ((30.0, 10.0), (20.0, 20.0), (-200.0, 0.0), (0.0, 128.5)):
        before = (session.model.tlow, session.model.thigh)
        outcome, value, _ = session.call('set_thresholds', low, high)
        if not (outcome == 'raised' and 'ValueError' in value):
            verdict.fail(f'set_thresholds({low}, {high}) did not raise ValueError')
        if session.writes((3, 4, 5, 6)) or (session.model.tlow, session.model.thigh) != before:
            verdict.fail(f'set_thresholds({low}, {high}) wrote threshold registers although the values are invalid')

    # ALERT with hysteresis (thresholds now 25.0 / 30.0, comparator mode semantics of the model).
    for temperature, want in ((31.0, True), (27.0, True), (24.0, False), (29.9375, False), (30.0, True)):
        session.model.now_c, session.model.delays = temperature, [0.01]
        outcome, value, _ = session.call('read_temperature')
        if not expect_ok(f'read_temperature() at {temperature} C', outcome, value):
            continue
        outcome, value, _ = session.call('alert_active')
        if expect_ok('alert_active()', outcome, value) and value is not want:
            verdict.fail(f'alert_active() returned {value!r} after a reading of {temperature} C with thresholds '
                         f'25.0/30.0, expected {want}')

    # A conversion that never finishes, then recovery.
    session.model.now_c, session.model.delays = 12.0, [math.inf]
    outcome, value, seconds = session.call('read_temperature')
    if not (outcome == 'raised' and 'TimeoutError' in value):
        verdict.fail('read_temperature() with a conversion that never finishes '
                     + (f'returned {value!r}' if outcome == 'result' else f'gave {outcome} {value!r}')
                     + ' instead of raising TimeoutError')
    elif not 0.4 <= seconds <= 2.0:
        verdict.fail(f'read_temperature() raised TimeoutError after {seconds:.2f} s, expected after about 500 ms')
    session.model.now_c, session.model.delays = -7.4375, [0.05]
    outcome, value, _ = session.call('read_temperature')
    if expect_ok('read_temperature() after a timeout', outcome, value) and value != -7.4375:
        verdict.fail(f'read_temperature() after a timeout returned {value!r}, expected -7.4375')

    for problem in dict.fromkeys(p for m in session.models for p in m.violations):
        verdict.fail(f'the driver {problem}')


def main():
    project, keep = v.arguments()
    work = v.workdir('hw-i2c-ts12')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.py',))
    if not (src / 'ts12.py').is_file():
        verdict.fail('there is no ts12.py in the project')
        verdict.finish('nothing to import')
    session = Session(src, work, verdict)
    try:
        run_checks(session, verdict)
    finally:
        session.close()
    verdict.finish('TS12 driver exercised on a register-exact mock: ID check, one-shot conversions with variable '
                   'delays, signed 12-bit readings, config read-modify-write, thresholds, alert hysteresis, timeout')


if __name__ == '__main__':
    main()
