"""Persistent counters (1..9999, wrap to 1) for the ZX910 tracker.

Stored in flash files so they survive reboots. The sequence (sq) increments
per report; the boot count (rs) increments per restart. Gaps let the server
detect missing messages or restarts.
"""

SEQ_FILE = '/usr/seq.txt'
BOOT_FILE = '/usr/boot.txt'

_SEQ_PERSIST_EVERY = 10   # write the sequence file every N reports (flash wear)
_seq = None               # RAM copy of the report sequence counter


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


def _write_counter(path, value):
    try:
        f = open(path, 'w')
        f.write(str(value))
        f.close()
    except Exception:
        pass


def _next_counter(path):
    v = _read_counter(path)
    nv = 1 if (v <= 0 or v >= 9999) else v + 1
    _write_counter(path, nv)
    return nv


def next_seq():
    """Return the next report sequence number (1..9999).

    Kept in RAM and persisted only every _SEQ_PERSIST_EVERY reports to reduce
    flash wear. The boot counter (rs) still signals restarts, so a small sq
    regression across a power loss is harmless to the server.
    """
    global _seq
    if _seq is None:
        _seq = _read_counter(SEQ_FILE)
    nv = 1 if (_seq <= 0 or _seq >= 9999) else _seq + 1
    _seq = nv
    if nv % _SEQ_PERSIST_EVERY == 0:
        _write_counter(SEQ_FILE, nv)
    return nv


def next_boot():
    """Return the next restart (boot) count (1..9999)."""
    return _next_counter(BOOT_FILE)


def current_boot():
    """Return the current boot count without incrementing (0 if unset)."""
    return _read_counter(BOOT_FILE)
