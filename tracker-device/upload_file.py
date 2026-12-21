"""PC-side: upload a local file to the device filesystem (base64 + paste mode)."""
import sys
import time
import base64
import serial


def main():
    local = sys.argv[1]
    remote = sys.argv[2]
    port = sys.argv[3] if len(sys.argv) > 3 else "COM10"
    baud = int(sys.argv[4]) if len(sys.argv) > 4 else 115200

    with open(local, "rb") as f:
        data = f.read()
    b64 = base64.b64encode(data).decode("ascii")

    script = (
        "import ubinascii\n"
        "data = ubinascii.a2b_base64('%s')\n"
        "f = open('%s', 'wb')\n"
        "f.write(data)\n"
        "f.close()\n"
        "print('written', len(data), 'bytes')\n"
        "print('=== done ===')\n"
    ) % (b64, remote)

    s = serial.Serial(port, baud, timeout=0.5)
    s.reset_input_buffer()
    s.write(b"\x03"); time.sleep(0.3); s.read(100000)
    s.write(b"\x03"); time.sleep(0.3); s.read(100000)
    s.write(b"\r\n"); time.sleep(0.4); s.read(100000)
    s.write(b"\x05"); time.sleep(0.6); s.read(100000)  # paste mode

    enc = script.encode("utf-8")
    CHUNK = 128
    for i in range(0, len(enc), CHUNK):
        s.write(enc[i:i + CHUNK])
        time.sleep(0.015)
    time.sleep(0.5)
    s.write(b"\x04")  # execute

    out = b""
    end = time.time() + 15
    while time.time() < end:
        try:
            d = s.read(100000)
        except Exception:
            break
        if d:
            out += d
        if b"=== done ===" in out:
            break
        time.sleep(0.1)
    try:
        s.close()
    except Exception:
        pass
    print(out.decode("utf-8", "replace"))


if __name__ == "__main__":
    main()
