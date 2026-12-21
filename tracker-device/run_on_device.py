"""PC-side helper: run a QuecPython .py file on the device's REPL over COM.

Usage:  python run_on_device.py gnss_check.py COM10 115200

It interrupts any running script, enters paste mode, sends the file, executes
it (Ctrl+D) and prints whatever the device returns.
"""

import sys
import time
import serial


def main():
    script = sys.argv[1] if len(sys.argv) > 1 else "gnss_check.py"
    port = sys.argv[2] if len(sys.argv) > 2 else "COM10"
    baud = int(sys.argv[3]) if len(sys.argv) > 3 else 115200

    with open(script, "rb") as f:
        code = f.read()

    # Strip the leading module docstring (the big explanation block) so the
    # paste payload stays small; it is not needed on the device.
    text = code.decode("utf-8")
    a = text.find('"""')
    if a != -1:
        b = text.find('"""', a + 3)
        if b != -1:
            text = text[:a] + text[b + 3:]
    code = text.encode("utf-8")

    print("Connecting to %s @ %d ..." % (port, baud))
    s = serial.Serial(port, baud, timeout=0.4)
    s.reset_input_buffer()

    def drain(tag=""):
        time.sleep(0.3)
        d = s.read(100000)
        if d and tag:
            print("[%s] %r" % (tag, d[:120]))
        return d

    # 1) interrupt anything running and get a clean prompt
    s.write(b"\x03"); drain()
    s.write(b"\x03"); drain()
    s.write(b"\r\n"); drain()

    # 2) enter paste mode
    s.write(b"\x05")  # Ctrl+E
    banner = drain("paste-banner")

    # 3) send the code in small chunks so the device UART RX buffer keeps up
    #    (blasting the whole file at once makes QuecPython paste mode drop bytes)
    CHUNK = 64
    for i in range(0, len(code), CHUNK):
        s.write(code[i:i + CHUNK])
        time.sleep(0.015)
    time.sleep(0.5)

    # 4) execute
    s.write(b"\x04")  # Ctrl+D

    # 5) collect + stream output in real time
    out = b""
    deadline = time.time() + 200
    while time.time() < deadline:
        try:
            d = s.read(100000)
        except Exception as e:
            print("[device reset/disconnected during read: %s]" % e)
            break
        if d:
            out += d
            sys.stdout.write(d.decode("utf-8", "replace"))
            sys.stdout.flush()
        if (b"GNSS check complete" in out or b"=== done ===" in out) and out.rstrip().endswith(b">>>"):
            break
        time.sleep(0.1)

    try:
        s.close()
    except Exception:
        pass

    print("\n[collected %d bytes]" % len(out))


if __name__ == "__main__":
    main()
