"""Read-only roaming probe for the ZX910 running QuecPython.

Run manually from QPYcom, the same way as diagnostics.py. This script only reads
network and SIM state; it never configures the modem or changes roaming, so it is
safe to run repeatedly.

Purpose:
  1. See whether the SIM is currently roaming.
  2. Capture the exact return shapes of the net/sim APIs on this firmware build
     (those shapes vary between QuecPython releases). The output tells us what to
     wire into main.py for a `roaming` report field.

Roaming in 3GPP terms: the SIM registers on a network that is not its Home PLMN.
The home PLMN is the MCC/MNC at the start of the IMSI; the visited PLMN is the
MCC/MNC of the cell the modem is currently camped on. When they differ, the device
is roaming.
"""

import sys


def call(label, module_name, function_name, args=()):
    try:
        module = __import__(module_name)
        function = getattr(module, function_name)
        value = function(*args)
        print(label, repr(value))
        return value
    except Exception as exc:
        print(label, "unavailable:", repr(exc))
        return None


print("=== ZX910 roaming probe ===")
print("Python implementation:", sys.implementation)

# 1) SIM identity. The IMSI begins with the home MCC (3 digits) and MNC (2-3 digits).
call("SIM status:", "sim", "getStatus")
imsi = call("SIM IMSI:", "sim", "getImsi")
call("SIM ICCID:", "sim", "getIccid")

# 2) Registration state. net.getState()[1][0]:
#    0 = not registered / not searching, 1 = registered home, 2 = searching,
#    3 = registration denied, 4 = unknown, 5 = registered ROAMING.
#    (The tracker's network_ok() already treats 1 and 5 as "online".)
call("Network state (getState):", "net", "getState")

# 3) Current serving operator. On most builds this includes the MCC/MNC.
call("Operator name:", "net", "operatorName")

# 4) Serving cell info (usually contains mcc/mnc/tac/cell id).
call("Cell info (getCellInfo):", "net", "getCellInfo")

# 5) Signal strength.
call("Signal (csqQueryPoll):", "net", "csqQueryPoll")

# 6) Any roaming/selection helpers this build may expose. Names vary by release;
#    missing ones simply print "unavailable".
for fn in ("getCi", "getMnc", "getMcc", "getTac", "nitzTime", "getNetMode"):
    call("net.%s:" % fn, "net", fn)

print("=== Roaming probe complete ===")
