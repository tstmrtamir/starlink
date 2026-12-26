"""ZX910 motion sensor (MiraMEMS DA215S) driver.

The accelerometer is at I2C address 0x26 on I2C0 group 1, gated by GPIO40 (bus
power) and GPIO23 (sensor power). It powers on suspended; writing 0x1E to
register 0x11 clears the suspend bit and starts measurement. X/Y/Z are at
registers 0x02..0x07 (16-bit signed little-endian, ~16000 counts = 1g).

Each read opens the bus, wakes the sensor, samples, and releases the bus again,
so it can share I2C0 group 1 with the charger (which owns the bus while on USB).
GPIO40 gates the shared bus power and must stay high: releasing it drops USB on
this board, so it is raised on first use and never lowered.
"""

ADDR = 0x26
WAKE_REG = 0x11
WAKE_VALUE = 0x1E


class Motion:
    def __init__(self, threshold=2000):
        self.threshold = threshold
        self.quiet = 0
        self._bus = None
        self._pin40 = None
        self._pin23 = None
        self._last = None

    def _open(self):
        import utime
        from machine import I2C, Pin
        if self._pin40 is None:
            # Shared bus power: raise once, never release (dropping GPIO40
            # disconnects USB on this board).
            self._pin40 = Pin(Pin.GPIO40, Pin.OUT, Pin.PULL_DISABLE, 1)
        if self._pin23 is None:
            self._pin23 = Pin(Pin.GPIO23, Pin.OUT, Pin.PULL_DISABLE, 1)
        if self._bus is None:
            self._bus = I2C(I2C.I2C0, I2C.STANDARD_MODE, 1)
        self._wr(WAKE_REG, WAKE_VALUE)
        utime.sleep_ms(50)  # let the sensor settle after wake

    def _close(self):
        from machine import Pin
        if self._bus is not None:
            try:
                self._bus.close()
            except Exception:
                pass
            self._bus = None
        if self._pin23 is not None:
            try:
                Pin(Pin.GPIO23, Pin.IN, Pin.PULL_DISABLE)
            except Exception:
                pass
            self._pin23 = None
        # GPIO40 stays driven high: it powers the shared bus and USB.

    def _rd(self, reg):
        buf = bytearray([0xa5])
        if self._bus.read(ADDR, bytearray([reg]), 1, buf, 1, 0) != 0:
            raise OSError('motion read')
        return buf[0]

    def _wr(self, reg, val):
        if self._bus.write(ADDR, bytearray([reg]), 1, bytearray([val]), 1) != 0:
            raise OSError('motion write')

    def read(self):
        self._open()
        try:
            axes = []
            for base in (0x02, 0x04, 0x06):
                lo = self._rd(base)
                hi = self._rd(base + 1)
                value = lo | (hi << 8)
                if value >= 0x8000:
                    value -= 0x10000
                axes.append(value)
            return tuple(axes)
        finally:
            self._close()

    def moving(self):
        """Return True when acceleration changed by more than the threshold."""
        xyz = self.read()
        if self._last is None:
            self._last = xyz
            return False
        delta = max(abs(a - b) for a, b in zip(xyz, self._last))
        self._last = xyz
        if delta > self.threshold:
            self.quiet = 0
            return True
        self.quiet = min(255, self.quiet + 1)
        return False
