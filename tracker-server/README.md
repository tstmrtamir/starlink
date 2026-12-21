# Tracker Studio development server

The device connects to TCP port 15199. The dashboard backend listens only on 127.0.0.1:18788 and must be published through an HTTPS reverse proxy using the configured hostname. Do not expose the backend directly to the internet. Dashboard users sign in using the password configured with `python3 set_password.py`; that command stores a salted scrypt hash in `password.hash` with private permissions.

The development server accepts only the configured device ID, but this is not cryptographic device authentication. Anyone who knows that ID and can reach the tracker port might impersonate the device. Packet logs can contain sensitive identifiers, location and network details; keep the database and server directory private. This is experimental software.

The implementation was tested locally with observed login, status and cell report packets, and a published example GPS packet. GPS and interval setting remain unverified with the live device. Cell-tower reports are stored as raw packets; they are not converted to coordinates. A server response to the device's settings-synchronization request is intentionally not synthesized because its complete settings are not yet known.

The interval API reports only that a command was sent; it does not claim that the tracker applied it. Verify independently by reading the interval from the device. The tracker parser supports only a subset of possible packet variants and may disconnect on unrecognized frames.

The dashboard also sends the documented Topin commands for starting/stopping the find function and requesting a fresh location. The related protocol says find can activate a speaker; the actual light/sound behavior and support on the ZX910P must be verified physically. A sent command is not proof that the tracker applied it. The server does not currently configure roaming because a compatible network command has not been established.
