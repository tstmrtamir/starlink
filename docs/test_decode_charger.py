"""Synthetic framing tests. No private capture required."""
from contextlib import redirect_stdout
from io import StringIO
import unittest

from decode_charger import ChargerLog


def packet(index, tick=1000):
    s = ('[%d,fan54015_dump_regs,200]  i = %d, data = %x\r\n' %
         (tick, index, index + 16)).encode()
    s += bytes(4 - len(s) % 4)
    header = '10' + format(0x68007800 + len(s), '032b')
    words = ['10' + format(int.from_bytes(s[i:i+4], 'little'), '032b')
             for i in range(0, len(s), 4)]
    words.insert(3, '1' * 53 + '0')
    bits = '000101' + header + ''.join(words)
    bits += '0' * (-len(bits) % 8)
    return int(bits, 2).to_bytes(len(bits)//8, 'big')


class TestDecode(unittest.TestCase):
    def test_complete(self):
        log = ChargerLog()
        raw = b''.join(packet(i) for i in range(15))
        out = StringIO()
        with redirect_stdout(out):
            log.consume(raw, 71)
            log.consume(raw[71:])
        self.assertEqual(log.dumps, 1)
        self.assertEqual(log.rows, 15)
        self.assertIn(bytes(range(16,31)).hex(' ').upper(), out.getvalue())

    def test_missing_reboot_or_gap(self):
        for tick in (0, 999, 9000):
            log = ChargerLog()
            with redirect_stdout(StringIO()):
                log.consume(b''.join(packet(i) for i in range(14)))
                if tick:
                    log.consume(packet(14, tick))
                else:
                    log.consume(packet(14)[:-7])
            self.assertEqual(log.dumps, 0)


if __name__ == '__main__':
    unittest.main()
