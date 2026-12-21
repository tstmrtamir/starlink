"""PC-side: check if COM10 REPL is alive and soft-reset the device to recover it."""
import serial
import time

PORT, BAUD = "COM10", 115200


def main():
    try:
        s = serial.Serial(PORT, BAUD, timeout=0.5)
    except Exception as e:
        print("OPEN FAIL:", e)
        print("-> COM10 is held by another program (QPYcom?). Close it and retry.")
        return

    s.reset_input_buffer()

    # 1) interrupt anything running
    s.write(b"\x03")
    time.sleep(0.4)
    d1 = s.read(100000)
    print("after Ctrl+C 1:", repr(d1[:200]))

    s.write(b"\x03")
    time.sleep(0.4)
    d2 = s.read(100000)
    print("after Ctrl+C 2:", repr(d2[:200]))

    # 2) soft reset
    s.write(b"\x04")
    time.sleep(2.0)
    d3 = s.read(100000)
    print("after Ctrl+D (soft reset):")
    print(d3.decode("utf-8", "replace")[:800])

    # 3) prompt check
    s.write(b"\r\n")
    time.sleep(0.5)
    d4 = s.read(100000)
    print("after newline:", repr(d4[:200]))

    alive = (b">>>" in d3) or (b">>>" in d4)
    print("\nRESULT: REPL", "ALIVE" if alive else "NOT RESPONDING")
    s.close()


if __name__ == "__main__":
    main()
