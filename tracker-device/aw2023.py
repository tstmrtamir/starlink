"""AW2023 RGB LED driver for the ZX910 tracker (Quectel EG800Z, QuecPython).

The device's big centre RGB LED is driven by an AW2023-class I2C LED driver
at 7-bit address 0x45 (recovered from the original firmware disassembly).
It is NOT GPIO-controlled.

IMPORTANT: this QuecPython build's I2C API is:
    i2c.read(slaveaddr, regaddr[bytearray], regaddr_len, databuf, datasize, dalay)
    i2c.write(slaveaddr, regaddr[bytearray], regaddr_len, databuf, datasize, dalay)
Both return 0 on success and -1 on NACK (they do not raise on NACK).

BLOCKER: the ZX910 wires this LED (and the motion sensor) to the EG800Z's
I2C on module pads 66 (SDA) / 67 (SCL) (QuecOpen channel 1). The generic
QuecPython EG800Z firmware maps its I2C0/I2C1 to *different* pads, so a scan
of I2C0/I2C1 finds nothing. Reaching the LED therefore needs either a custom
QuecPython build with the ZX910 pin-map, or the manufacturer's schematic to
confirm which QuecPython-accessible pins (if any) carry SCL/SDA.

Register map (from firmware disassembly):
    0x00  reset          -> write 0x55, then delay 5 ms
    0x01  global enable  -> write 0x01
    0x04  config         -> clear bits 0..1 (read-modify-write)
    0x30  channel enable -> bit0=R, bit1=G, bit2=B  (0x07 = all on);
                            bit5 also cleared
    0x34  red brightness   (0..255)
    0x35  green brightness (0..255)
    0x36  blue brightness  (0..255)

Charge light (from firmware): charging = red 0x32, full = green 0x32, idle = off.
Flashlight: all channels full (white).
"""

from machine import I2C
import utime

I2C_ADDR = 0x45

RED = (0xFF, 0x00, 0x00)
GREEN = (0x00, 0xFF, 0x00)
BLUE = (0x00, 0x00, 0xFF)
WHITE = (0xFF, 0xFF, 0xFF)

_i2c = None
_bus = 0


def init(bus=0, mode=I2C.FAST_MODE):
    """Open the I2C bus. bus 0 or 1; the board's I2C may live on either."""
    global _i2c, _bus
    _i2c = I2C(bus, mode)
    _bus = bus


def _wr(reg, val):
    _i2c.write(I2C_ADDR, bytearray([reg]), 1, bytearray([val]), 1, 0)


def _rd(reg):
    buf = bytearray(1)
    _i2c.read(I2C_ADDR, bytearray([reg]), 1, buf, 1, 0)
    return buf[0]


def probe(bus):
    """Return True if the AW2023 ACKs a reset-register write on this bus."""
    try:
        i2c = I2C(bus, I2C.FAST_MODE)
        return i2c.write(I2C_ADDR, bytearray([0x00]), 1, bytearray([0x55]), 1, 0) == 0
    except Exception:
        return False


def detect():
    """Find and open the bus that has the AW2023. Returns bus number or None."""
    global _i2c, _bus
    for bus in (0, 1):
        if probe(bus):
            init(bus)
            return bus
    return None


def setup():
    """Reset and enable the chip (mirrors the firmware init sequence)."""
    _wr(0x00, 0x55)                       # software reset
    utime.sleep_ms(5)
    _wr(0x01, 0x01)                       # global enable
    _wr(0x04, _rd(0x04) & 0xFC)           # clear config bits 0..1
    _wr(0x30, (_rd(0x30) & 0xDF) | 0x07)  # clear bit5, enable R+G+B channels


def set_rgb(r, g, b):
    """Set the three channel brightnesses (0..255)."""
    _wr(0x34, r)
    _wr(0x35, g)
    _wr(0x36, b)


def off():
    set_rgb(0, 0, 0)


def charge(charging, full=False):
    """Mirror the firmware charge light: red while charging, green when full."""
    if charging and not full:
        set_rgb(0x32, 0, 0)
    elif charging and full:
        set_rgb(0, 0x32, 0)
    else:
        off()


def flashlight(on=True):
    set_rgb(0xFF, 0xFF, 0xFF) if on else off()

