"""Persistent FIFO. A backup protects the queue during replacement."""
import ujson
import uos
import _thread

BUF_FILE = '/usr/buffer.txt'
MAX_ENTRIES = 500
_lock = _thread.allocate_lock()


def _exists(path):
    try:
        uos.stat(path)
        return True
    except OSError:
        return False


def _recover():
    backup = BUF_FILE + '.bak'
    if not _exists(BUF_FILE) and _exists(backup):
        uos.rename(backup, BUF_FILE)


def _read_lines():
    _recover()
    if not _exists(BUF_FILE):
        return []
    with open(BUF_FILE, 'r') as f:
        return [line for line in f.read().split('\n') if line]


def _write_lines(lines):
    tmp = BUF_FILE + '.tmp'
    backup = BUF_FILE + '.bak'
    with open(tmp, 'w') as f:
        if lines:
            f.write('\n'.join(lines) + '\n')
        f.flush()
    if _exists(backup):
        uos.remove(backup)
    if _exists(BUF_FILE):
        uos.rename(BUF_FILE, backup)
    try:
        uos.rename(tmp, BUF_FILE)
    except Exception:
        _recover()
        raise
    if _exists(backup):
        uos.remove(backup)


def append(payload):
    _lock.acquire()
    try:
        lines = _read_lines()
        if len(lines) >= MAX_ENTRIES:
            raise OSError('offline queue full')
        lines.append(ujson.dumps(payload))
        _write_lines(lines)
    finally:
        _lock.release()


def count():
    _lock.acquire()
    try:
        return len(_read_lines())
    finally:
        _lock.release()


def read_bulk(n):
    _lock.acquire()
    try:
        # Stop on corruption; skipping lines makes acknowledgements ambiguous.
        return [ujson.loads(line) for line in _read_lines()[:n]]
    finally:
        _lock.release()


def remove(n):
    _lock.acquire()
    try:
        _write_lines(_read_lines()[n:])
    finally:
        _lock.release()
