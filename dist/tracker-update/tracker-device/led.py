"""Status LED control for the ZX910 tracker (active-high).

GPIO17 = red (power/charge), GPIO28 = blue (GPS), GPIO36 = yellow (network).

Modes: OFF, ON (solid), FAST (300 ms blink), SLOW (2000 ms blink).
Call led.update() periodically (non-blocking) to advance the blink patterns.
"""

from machine import Pin
import utime

RED = 17
BLUE = 28
YELLOW = 36

OFF = 0
ON = 1
FAST = 2
SLOW = 3

FAST_MS = 300
SLOW_MS = 2000

_pins = {}
_mode = {}
_on = {}
_last = {}


def init():
    for name, gpio in (('red', RED), ('blue', BLUE), ('yellow', YELLOW)):
        _pins[name] = Pin(getattr(Pin, 'GPIO%d' % gpio), Pin.OUT, Pin.PULL_DISABLE, 0)
        _mode[name] = OFF
        _on[name] = 0
        _last[name] = utime.ticks_ms()


def set(name, mode):
    if _mode.get(name) == mode:
        return
    _mode[name] = mode
    _last[name] = utime.ticks_ms()
    if mode == OFF:
        _on[name] = 0
        _pins[name].write(0)
    elif mode == ON:
        _on[name] = 1
        _pins[name].write(1)
    else:  # FAST or SLOW: start blinking from ON
        _on[name] = 1
        _pins[name].write(1)


def update():
    now = utime.ticks_ms()
    for name in _pins:
        m = _mode[name]
        if m in (FAST, SLOW):
            period = FAST_MS if m == FAST else SLOW_MS
            if utime.ticks_diff(now, _last[name]) >= period:
                _on[name] = 0 if _on[name] else 1
                _pins[name].write(_on[name])
                _last[name] = now
