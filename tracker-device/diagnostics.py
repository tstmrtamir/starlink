"""Read-only first checks for the ZX910 running QuecPython.

Run manually from QPYcom; this script does not configure the modem or GPS.
"""

import sys


def check(label, module_name, function_name, args=()):
    try:
        module = __import__(module_name)
        function = getattr(module, function_name)
        print(label, function(*args))
    except Exception as exc:
        print(label, "unavailable:", repr(exc))


print("=== ZX910 diagnostics ===")
print("Python implementation:", sys.implementation)
check("SIM status:", "sim", "getStatus")
check("Network registration:", "net", "getState")
check("Current operator:", "net", "operatorName")
check("Signal strength:", "net", "csqQueryPoll")
check("Cellular data profile:", "dataCall", "getInfo", (1, 0))

for name in ("gnss", "quecgnss"):
    try:
        __import__(name)
        print("GNSS API:", name, "available")
    except ImportError:
        print("GNSS API:", name, "not available")
    except Exception as exc:
        print("GNSS API:", name, "error:", repr(exc))

print("=== Diagnostics complete ===")
