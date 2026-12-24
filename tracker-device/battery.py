"""Battery module for the ZX910 (QuecPython). Reads voltage via misc.Power."""

from misc import Power, USB
import utime

_last_check = None
millivolts = 0

# Millivolts at 0, 5, ... 90% from the ZX910 factory table (AP offset
# 0x29d3a8). Keep our existing 4200 mV display ceiling for the last 10%.
_MV = (3400, 3533, 3585, 3611, 3635, 3653, 3669, 3683, 3704, 3734,
       3761, 3798, 3832, 3885, 3929, 3983, 4030, 4100, 4151, 4176, 4200)


def get_voltage():
    """Trim both extremes from at least three valid samples out of five."""
    try:
        total = count = 0
        low, high = 65535, 0
        for _ in range(5):
            mv = Power.getVbatt()
            if mv <= 0:
                continue
            count += 1
            total += mv
            if mv < low:
                low = mv
            if mv > high:
                high = mv
        return (total - low - high) // (count - 2) if count >= 3 else 0
    except Exception:
        return 0


def critical():
    """Confirm a low supply without treating a missing reading as 0 V."""
    global millivolts
    for i in range(3):
        if i:
            utime.sleep_ms(1000)
        mv = get_voltage()
        if not mv:
            return False
        millivolts = mv
        if mv > 3400:
            return False
    return True


def check(shutdown, boot=False):
    global _last_check
    if not boot and _last_check is None:
        return
    now = utime.ticks_ms()
    if not boot and utime.ticks_diff(now, _last_check) < 15000:
        return
    _last_check = now
    if critical():
        shutdown()


def get_level(mv=None):
    """Estimate remaining percent from voltage, independent of USB status."""
    if mv is None:
        mv = get_voltage()
    if mv <= _MV[0]:
        return 0
    for i in range(1, len(_MV)):
        if mv < _MV[i]:
            lo = _MV[i - 1]
            return (i - 1) * 5 + (mv - lo) * 5 // (_MV[i] - lo)
    return 100


def charge_status():
    """Return USB connection status: 0 disconnected, 1 connected, -1 unknown.

    USB presence does not establish the actual charger or battery state.
    """
    try:
        return USB().getStatus()
    except Exception:
        return -1
