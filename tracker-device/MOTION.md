# ZX910 accelerometer investigation

## Resolved (2026-12-25)

The sensor is a **MiraMEMS DA215S** (Mir3da family) at **I²C address `0x26`** on
I2C0 group 1, gated by **GPIO40 (bus power)** and **GPIO23 (sensor power)**.

- **Wake**: write `0x1E` to register `0x11` (clears the suspend bit of the
  power-on default `0x9E`). The X/Y/Z data registers stay `0` until this write.
- **Data**: X/Y/Z at `0x02..0x07`, 16-bit signed little-endian.
  ~16,000–17,500 counts = 1g; the Z axis is gravity. Still → axes stable within
  <1,000 counts; shaking → axes swing to ±32,766.
- **Driver**: `tracker-device/motion.py` (`Motion`), deployed via `MODULES`.
  Each read opens the bus, wakes the sensor, samples, and releases the bus so it
  shares I2C0 with the charger (which owns the bus while on USB).
- **Integration (Option A, poll-based)**: `main.py` polls the sensor while on
  battery; once `quiet >= MOTION_STILL_READINGS` it extends the idle interval to
  `MOTION_IDLE_INTERVAL_S` and skips the frequent idle GPS checks, waking on
  motion (`MOTION_THRESHOLD` raw delta). GPS remains the authority for "moving".

The interrupt/wake-pin path (factory `WAKEUP5`) is not yet wired; that is the
deeper-sleep "Option B" follow-up.

The original ZX910.EU.28.20260610 AP binary supports two possible sensors.
The addresses below are execution addresses in the disassembly.

| Probe entry | Driver | I²C addresses | Register | Expected ID |
| --- | --- | --- | --- | --- |
| 0xa6c630 | QMA6100P | 0x12, 0x13 | 0x00 | 0x90 |
| 0xa6c974 | Mir3da family | 0x26, 0x27 | 0x01 | 0x13 |

Startup at 0xa74330 initializes QuecOpen GPIO 23. At 0xa75938 it drives
that output high, selects function 2 for module pins 67 and 66 and starts
I²C channel 1 in mode 0. The purpose of GPIO 23 is unknown. The factory
GNSS and LED identifiers differ from the working QuecPython identifiers.
Verify the mapping before driving any additional pins. The interrupt
callback at 0xa6c552 reads wake input 5.

## Bench test on EG800ZEULAR05A01M04_OCPU_QPY

Run motion_probe.py manually in an idle QuecPython REPL. Running the
probe while tracking could interfere with other bus users. Restart
the tracker after the test. Each row gives the device address, read
samples and whether all five match the expected ID.

Both channels returned -1 for all 136 targeted reads across standard and
fast modes, delay variants, a GNSS-powered trial and a final standard
mode trial with five attempts per address spaced by 100 ms. WAKEUP5
registered zero callbacks over 164 seconds. Motion during this window
was unconfirmed and the sensor had not been configured.

In a second test the operator confirmed shaking the tracker while the
callback was armed. Over 79.7 seconds WAKEUP5 produced zero callbacks.
All 2,000 additional samples across four polling windows read low.
The sensor was still unconfigured, so this test cannot establish whether
it is fitted or functional. Tracking restarted and the server acknowledged
the restart event with HTTP 200.

Obtain the board revision, component marking, sensor supply enable,
SCL/SDA and interrupt routing. Confirm power and bus activity during a
probe. Once identified, verify changing axis samples during tilt and
interrupts during walking before using motion to suppress GPS reports.
Keep ordinary tracking active if the sensor fails.
