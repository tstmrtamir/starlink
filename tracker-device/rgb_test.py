import sys
if '/usr' not in sys.path:
    sys.path.append('/usr')

from machine import Pin, I2C
import utime
import aw2023


RESERVED = {13, 14, 18, 19, 20, 21, 22, 29}
USED = {7, 17, 28, 36}   # GNSS enable + status LEDs

candidates = [g for g in range(1, 44) if g not in RESERVED and g not in USED]
if 23 in candidates:
    candidates.remove(23)
    candidates.insert(0, 23)   # GPIO23 first: firmware drives it HIGH before I2C

for g in candidates:
    print('enable GPIO%d HIGH ...' % g)
    try:
        Pin(getattr(Pin, 'GPIO%d' % g), Pin.OUT, Pin.PULL_DISABLE, 1)
    except Exception as e:
        print('  pin err:', e)
        continue
    utime.sleep_ms(50)
    bus = aw2023.detect()
    if bus is not None:
        print('FOUND AW2023 on I2C%d with GPIO%d HIGH' % (bus, g))
        aw2023.setup()
        print('red')
        aw2023.set_rgb(0xFF, 0, 0); utime.sleep_ms(600)
        print('green')
        aw2023.set_rgb(0, 0xFF, 0); utime.sleep_ms(600)
        print('white (flashlight)')
        aw2023.set_rgb(0xFF, 0xFF, 0xFF); utime.sleep_ms(600)
        aw2023.off()
        print('done')
        break
    Pin(getattr(Pin, 'GPIO%d' % g), Pin.OUT, Pin.PULL_DISABLE, 0)

print('=== done ===')
