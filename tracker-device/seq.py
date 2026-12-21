"""Persistent counters (1..9999, wrap to 1) for the ZX910 tracker.

Stored in flash files so they survive reboots. The sequence (sq) increments
per report; the boot count (rs) increments per restart. Gaps let the server
detect missing messages or restarts.
"""

SEQ_FILE = '/usr/seq.txt'
BOOT_FILE = '/usr/boot.txt'


def _read_counter(path):
    try:
        f = open(path, 'r')
        v = int(f.read().strip())
        f.close()
        if 1 <= v <= 9999:
            return v
    except Exception:
        pass
    return 0


def _next_counter(path):
    v = _read_counter(path)
    nv = 1 if (v <= 0 or v >= 9999) else v + 1
    try:
        f = open(path, 'w')
        f.write(str(nv))
        f.close()
    except Exception:
        pass
    return nv


def next_seq():
    """Return the next report sequence number (1..9999)."""
    return _next_counter(SEQ_FILE)


def next_boot():
    """Return the next restart (boot) count (1..9999)."""
    return _next_counter(BOOT_FILE)


def current_boot():
    """Return the current boot count without incrementing (0 if unset)."""
    return _read_counter(BOOT_FILE)
