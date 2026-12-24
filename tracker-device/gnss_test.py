"""One-shot GNSS check for the ZX910 (run from QPYcom or run_on_device.py)."""
import sys
if '/usr' not in sys.path:
    sys.path.append('/usr')

from gnss import init, get_position, power_off

init()
try:
    pos = get_position(180000)
    if pos:
        print('FIX:', pos)
    else:
        print('No fix. Check sky visibility, UART data and antenna.')
finally:
    power_off()
print('=== done ===')
