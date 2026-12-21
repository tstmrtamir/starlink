"""Battery module for the ZX910 (QuecPython). Reads voltage via misc.Power."""

from misc import Power, USB


def get_voltage():
    """Return battery voltage in millivolts (averaged over a few samples)."""
    try:
        total = 0
        for _ in range(5):
            total += Power.getVbatt()
        return int(total / 5)
    except Exception:
        return 0


def get_level():
    """Return battery level as a percentage (0-100), approximate linear map.

    4200 mV -> 100 %, 3000 mV -> 0 % (1S Li-ion cell).
    """
    mv = get_voltage()
    if mv >= 4200:
        return 100
    if mv <= 3000:
        return 0
    return int((mv - 3000) * 100 / 1200)


def charge_status():
    """Return USB connection status: 0 disconnected, 1 connected, -1 unknown.

    USB presence does not establish the actual charger or battery state.
    """
    try:
        return USB().getStatus()
    except Exception:
        return -1
