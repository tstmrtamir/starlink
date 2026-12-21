"""Temporary TCP capture for identifying a tracker's wire protocol.

This makes no device configuration changes. Optional login acknowledgement is
sent only after a complete login packet matches the expected device ID.
"""
import argparse
import datetime
import socket
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=15199)
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--ack-device", help="15-digit expected ID; acknowledge matching Topin login")
    args = parser.parse_args()
    deadline = time.monotonic() + args.seconds
    with socket.create_server((args.host, args.port), backlog=4) as server:
        server.settimeout(1)
        print(f"Listening on {args.host}:{args.port} for {args.seconds}s", flush=True)
        while time.monotonic() < deadline:
            try:
                conn, address = server.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(4)
                received = b""
                acknowledged = False
                conn.settimeout(15)
                while len(received) < 8192 and time.monotonic() < deadline:
                    try:
                        data = conn.recv(4096)
                    except (socket.timeout, OSError):
                        break
                    if not data:
                        break
                    received += data
                    stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
                    print(f"{stamp} {address[0]}:{address[1]} {data.hex()}", flush=True)
                    if args.ack_device and not acknowledged and len(received) >= 15:
                        login = received[:15]
                        if (login[:2] == b'xx' and login[3] == 1 and login[-2:] == b'\r\n'
                                and login[4:12].hex() == '0' + args.ack_device):
                            conn.sendall(b'xx' + bytes([login[2], 1, 1]) + b'\r\n')
                            acknowledged = True
                            print(f"{stamp} matching login acknowledged", flush=True)
                        else:
                            break
    print("Capture finished", flush=True)


if __name__ == "__main__":
    main()
