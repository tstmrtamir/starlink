"""AW2023 RGB LED driver (I2C address 0x45 on I2C0 group 1, gated by GPIO40 + GPIO37).

Pure register helpers: the caller owns the I2C bus and the power pins. Bench-verified
on 0635: reset writes 0x55 to reg 0x00, reg 0x01 bit 0 is the global enable,
regs 0x31-0x33 enable each colour channel, regs 0x34-0x36 set R/G/B brightness, and
reg 0x30 is the output mask (bit 0 = red, bit 1 = green, bit 2 = blue).
"""
import utime

ADDR = 0x45
CHIP_ID = 9

RESET = 0x00
GLOBAL = 0x01
MODE = 0x04
OUTPUT = 0x30
CHANNELS = (0x31, 0x32, 0x33)
BRIGHT = (0x34, 0x35, 0x36)

LEVEL = 96  # moderate brightness, confirmed visible on the bench

COLORS = {
    'red': (LEVEL, 0, 0),
    'green': (0, LEVEL, 0),
    'blue': (0, 0, LEVEL),
    'off': (0, 0, 0),
}


def _write(bus, reg, value):
    # I2C.write takes 5 args (no delay) on this QuecPython build.
    if bus.write(ADDR, bytearray([reg]), 1, bytearray([value]), 1) != 0:
        raise OSError('aw2023 write')


def init(bus):
    """Reset and enable all three channels with every output dark."""
    utime.sleep_ms(20)   # let the AW2023 power rail settle after GPIO37 rises
    _write(bus, RESET, 0x55)
    utime.sleep_ms(10)
    _write(bus, GLOBAL, 0x01)
    utime.sleep_ms(10)
    _write(bus, MODE, 0x00)
    for channel in CHANNELS:
        _write(bus, channel, 0x01)
    for reg in BRIGHT:
        _write(bus, reg, 0x00)
    _write(bus, OUTPUT, 0x00)


def show(bus, color):
    """Light the LED with a named colour ('red', 'green', 'blue', 'off')."""
    rgb = COLORS[color]
    for reg, value in zip(BRIGHT, rgb):
        _write(bus, reg, value)
    mask = (1 if rgb[0] else 0) | (2 if rgb[1] else 0) | (4 if rgb[2] else 0)
    _write(bus, OUTPUT, mask)
