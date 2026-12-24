"""Manual ZX910 diagnostic. No sensor configuration or GPIO output writes."""
import utime
from machine import I2C


def probe(channel, mode, delay=0):
    bus = I2C(channel, mode)
    results = []
    try:
        utime.sleep_ms(50)
        for addr, reg, expected in ((0x12,0,0x90), (0x13,0,0x90),
                                    (0x26,1,0x13), (0x27,1,0x13)):
            samples = []
            for _ in range(5):
                buf = bytearray([0xa5])
                rc = bus.read(addr, bytearray([reg]), 1, buf, 1, delay)
                samples.append(buf[0] if rc == 0 else ('error', rc))
                utime.sleep_ms(100)
            results.append((hex(addr), samples, samples == [expected]*5))
    finally:
        bus.close()
    return results


if __name__ == '__main__':
    for channel in (I2C.I2C1, I2C.I2C0):
        for mode in (I2C.STANDARD_MODE, I2C.FAST_MODE):
            print(channel, mode, probe(channel, mode))
    print('=== done ===')
