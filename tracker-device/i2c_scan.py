import sys
if '/usr' not in sys.path:
    sys.path.append('/usr')
from machine import I2C, Pin
import utime

RESERVED = {13, 14, 18, 19, 20, 21, 22, 29}
USED = {7, 17, 28, 36}

candidates = [g for g in range(1, 44) if g not in RESERVED and g not in USED]

i2c0 = I2C(0, 1)
i2c1 = I2C(1, 1)

def scan(i2c):
    found = []
    for a in range(0x08, 0x78):
        buf = bytearray(1)
        if i2c.read(a, bytearray(0), 0, buf, 1, 10) == 0:
            found.append(a)
    return found

for g in candidates:
    Pin(getattr(Pin, 'GPIO%d' % g), Pin.OUT, Pin.PULL_DISABLE, 1)
    utime.sleep_ms(60)
    f0 = scan(i2c0)
    f1 = scan(i2c1)
    if f0 or f1:
        print('GPIO%d HIGH -> I2C0:%s I2C1:%s' % (g, [hex(a) for a in f0], [hex(a) for a in f1]))
    Pin(getattr(Pin, 'GPIO%d' % g), Pin.OUT, Pin.PULL_DISABLE, 0)

print('=== done ===')














