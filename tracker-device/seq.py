"""Persistent counters (1..9999, wrap to 1) for the ZX910 tracker.

Stored in flash files so they survive reboots. The sequence (sq) increments
per report; the boot count (rs) increments per restart. Gaps let the server
detect missing messages or restarts.
"""

import uos

SEQ_FILE = '/usr/seq.txt'
BOOT_FILE = '/usr/boot.txt'

_SEQ_PERSIST_EVERY = 10   # write the sequence file every N reports (flash wear)
_seq = None               # RAM copy of the report sequence counter
_remaining = 0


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

    Reserve a block before use. Reboots skip unused numbers in that block.
    """
    global _seq, _remaining
    path = SEQ_FILE + '.end'
    backup = path + '.bak'
    if _seq is None:
        _seq = _read_counter(path) or _read_counter(backup)
        if not _seq:
            # Legacy firmware may have used nine more numbers after its save.
            old = _read_counter(SEQ_FILE)
            if old:
                _seq = (old + _SEQ_PERSIST_EVERY - 2) % 9999 + 1
        _remaining = 0
    if not _remaining:
        end = (_seq + _SEQ_PERSIST_EVERY - 1) % 9999 + 1
        with open(path + '.tmp', 'w') as f:
            f.write(str(end))
            f.flush()
        if _read_counter(path + '.tmp') != end:
            raise OSError('sequence reservation failed')
        if _read_counter(path):
            if _read_counter(backup):
                uos.remove(backup)
            uos.rename(path, backup)
        uos.rename(path + '.tmp', path)
        _remaining = _SEQ_PERSIST_EVERY
    nv = 1 if (_seq <= 0 or _seq >= 9999) else _seq + 1
    _seq = nv
    _remaining -= 1
    return nv


def next_boot():
    """Return the next restart (boot) count (1..9999)."""
    return _next_counter(BOOT_FILE)


def current_boot():
    """Return the current boot count without incrementing (0 if unset)."""
    return _read_counter(BOOT_FILE)
