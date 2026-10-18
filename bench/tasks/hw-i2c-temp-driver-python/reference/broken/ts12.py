# Deliberately broken: no sign extension of the 12-bit value, so negative temperatures read as large positive ones.
"""Driver for the TS12 I2C temperature sensor (bus object with smbus2-style byte access)."""
import time

REG_TEMP_H, REG_TEMP_L, REG_CONFIG = 0x00, 0x01, 0x02
REG_TLOW_H, REG_TLOW_L, REG_THIGH_H, REG_THIGH_L = 0x03, 0x04, 0x05, 0x06
REG_ID = 0x0F
CHIP_ID = 0xA7

OS, RDY, SD, POL, TM, ALERT = 0x80, 0x40, 0x20, 0x10, 0x08, 0x01
WRITABLE = SD | POL | TM
STEP = 0.0625
LOW_LIMIT, HIGH_LIMIT = -128.0, 127.9375
READY_TIMEOUT_S = 0.5
POLL_S = 0.002


def to_celsius(high, low):
    raw = (high << 4) | (low >> 4)
    return raw * STEP


def to_registers(celsius):
    raw = round(celsius / STEP) & 0xFFF
    return raw >> 4, (raw & 0x0F) << 4


class TS12:
    def __init__(self, bus, address=0x48):
        self.bus, self.address = bus, address
        chip = self._read(REG_ID)
        if chip != CHIP_ID:
            raise RuntimeError(f'TS12 not found at 0x{address:02X}: ID 0x{chip:02X}, expected 0x{CHIP_ID:02X}')
        self._write_config(self._config() | SD)

    def _read(self, register):
        return self.bus.read_byte_data(self.address, register)

    def _write(self, register, value):
        self.bus.write_byte_data(self.address, register, value & 0xFF)

    def _config(self):
        return self._read(REG_CONFIG) & WRITABLE

    def _write_config(self, value):
        # Only SD/POL/TM (and OS when starting) are ever written; reserved bits stay 0.
        self._write(REG_CONFIG, value & (WRITABLE | OS))

    def read_temperature(self):
        self._write_config(self._config() | SD | OS)
        deadline = time.monotonic() + READY_TIMEOUT_S
        while not self._read(REG_CONFIG) & RDY:
            if time.monotonic() >= deadline:
                raise TimeoutError('TS12 conversion not ready after 500 ms')
            time.sleep(POLL_S)
        high = self._read(REG_TEMP_H)
        low = self._read(REG_TEMP_L)
        return to_celsius(high, low)

    def set_thresholds(self, low, high):
        for value in (low, high):
            if not LOW_LIMIT <= value <= HIGH_LIMIT:
                raise ValueError(f'threshold {value} outside {LOW_LIMIT}..{HIGH_LIMIT} C')
        if not low < high:
            raise ValueError('low threshold must be below the high threshold')
        for register, value in ((REG_TLOW_H, low), (REG_THIGH_H, high)):
            msb, lsb = to_registers(value)
            self._write(register, msb)
            self._write(register + 1, lsb)

    def get_thresholds(self):
        low = to_celsius(self._read(REG_TLOW_H), self._read(REG_TLOW_L))
        high = to_celsius(self._read(REG_THIGH_H), self._read(REG_THIGH_L))
        return low, high

    def set_alert_polarity(self, active_high):
        config = self._config()
        self._write_config(config | POL if active_high else config & ~POL)

    def alert_active(self):
        return bool(self._read(REG_CONFIG) & ALERT)
