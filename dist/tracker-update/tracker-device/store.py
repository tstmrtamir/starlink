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


def _lines():
    _recover()
    if not _exists(BUF_FILE):
        return
    with open(BUF_FILE, 'r') as f:
        for line in f:
            if line.strip():
                yield line


def _write_lines(lines):
    tmp = BUF_FILE + '.tmp'
    backup = BUF_FILE + '.bak'
    with open(tmp, 'w') as f:
        for line in lines:
            f.write(line.rstrip('\r\n') + '\n')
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
        size = 0
        separator = ''
        for line in _lines():
            size += 1
            separator = '' if line.endswith('\n') else '\n'
        if size >= MAX_ENTRIES:
            raise OSError('offline queue full')
        with open(BUF_FILE, 'a') as f:
            f.write(separator + ujson.dumps(payload) + '\n')
            f.flush()
    finally:
        _lock.release()


def count():
    _lock.acquire()
    try:
        return sum(1 for _ in _lines())
    finally:
        _lock.release()


def _decode(line):
    item = ujson.loads(line)
    if not isinstance(item, dict):
        raise ValueError('invalid report')
    return item


def _valid_lines():
    for line in _lines():
        try:
            _decode(line)
        except ValueError:
            with open(BUF_FILE + '.bad', 'a') as bad:
                bad.write(line.rstrip('\r\n') + '\n')
                bad.flush()
            print('[store] quarantined damaged record')
            continue
        yield line


def _batch(n):
    batch = []
    for line in _lines():
        batch.append(_decode(line))
        if len(batch) >= n:
            break
    return batch


def read_bulk(n):
    _lock.acquire()
    try:
        if n <= 0:
            return []
        try:
            return _batch(n)
        except ValueError:
            # Repair before acknowledging any prefix, preserving FIFO order.
            _write_lines(_valid_lines())
            return _batch(n)
    finally:
        _lock.release()


def remove(n):
    _lock.acquire()
    try:
        _write_lines(line for index, line in enumerate(_lines()) if index >= n)
    finally:
        _lock.release()
