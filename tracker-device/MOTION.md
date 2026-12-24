# ZX910 accelerometer investigation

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
