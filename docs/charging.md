# ZX910 charging

## Summary

The ZX910 charger IC (I2C address `0x6A`, REG03 reads `0x37`) is **unidentified**
— its ID matches no known part (FAN54015, SGM4151x, BQ24157, ETA6937, etc.).
The register map is therefore unknown.

However, the **factory charge sequence was recovered by reverse-engineering**
(`docs/audit_factory_charger.py`) and **verified on the bench**. Charging works
by replaying that exact sequence; no register-map understanding is required, and
the driver never invents register values.

## Pins and bus

| Role | Python GPIO | Notes |
|---|---|---|
| Bus power | **40** | Drive high and **keep high** while USB is present. Dropping it drops USB on 0635. |
| Charger enable | **30** | High = disabled, low = enabled. |
| RGB LED enable | **37** | Drive high to power the AW2023 RGB LED (address `0x45`). |
| Charger I²C | `I2C0` group 1 | Address `0x6A` (read *and* write). |
| Shared bus | — | `0x26` motion sensor, `0x45` AW2023 LED ride the same bus/GPIO40. |

Both `charging.py` and `motion.py` raise GPIO40 before touching I2C0 group 1
and **never release it**: deasserting GPIO40 disconnects USB on 0635. Only the
peripheral pins (GPIO30, GPIO37, GPIO23) are released when a driver closes.

The driver also uses GPIO37 and the same bus/GPIO40 for the AW2023 RGB status
LED (`aw2023.py`): **red while charging, green when full, off on USB removal**.
The LED is best-effort — a failure never faults the charger.

## I²C write signature (gotcha)

- `I2C.read(addr, regaddr, regaddr_len, buf, size, delay)` — **6** args.
- `I2C.write(addr, regaddr, regaddr_len, data, size)` — **5** args (no `delay`).

Passing a 6th argument to `write` raises `TypeError` (not a NACK). The early
bench scripts made this mistake; the corrected form is used in `charging.py`.

## Factory charge sequence

The factory task writes 15 registers, then drives GPIO30 low, then re-asserts
REG01. Recovered order (from the audit emulator):

```
rd  REG03              # ID read (not checked)
GPIO30 = high          # setup
REG04 = 0x80           # reset-related write
REG06 = 0x7C           # safety fields
REG06 = 0x7C
REG01 = 0x48
REG01 = 0xC8
REG01 = 0xC8
REG02 = 0xC2           # charge-voltage field (x3)
REG02 = 0xC2
REG02 = 0xC2
REG05 = 0x04           # timer/termination
rd  REG03              # ID re-check
REG01 = 0x48
REG07 = 0x00
REG04 = 0x00
REG04 = 0x00
REG01 = 0x48
GPIO30 = low           # enable
rd  REG01, write 0x48  # control re-assert
```

Observed register values:

| Register | Default (fresh power) | Charging | After termination |
|---|---|---|---|
| REG00 | `0xC0` | `0xD0` | `0xC0` |
| REG01 | `0x48` | `0x48` | `0x4C` (bit 2 = stop) |
| REG05 | `0x04` | `0x04` | `0x0C` (bit 3 set) |
| REG06 | `0x79` | `0x7D` | `0x7D` |

- `REG00 == 0xD0` means **charging**; `0xC0` means ready/stopped.
- Registers persist across VM soft-restarts (the charger IC stays powered while
  USB is present) and reset to defaults on a full USB power cycle.
- Charging terminal voltage is higher than the resting cell (IR rise): on 0635
  a cell resting at ~4.13 V read **4271 mV** as charge current started. The
  driver therefore accepts readings in **3.40–4.30 V**; `CHARGING_FULL_MV`
  (4180 mV) still drives the stop decision, and anything outside the window is
  a fault that stops charging.

## Charge behaviour (bench-verified)

- Charging works: from ~3.6 V it climbs toward ~4.2 V.
- The charger has a **~35-minute timer**: it terminates ~35 min after enable
  regardless of voltage (observed 4.03 V from a 3.61 V start and 4.15 V from a
  3.85 V start), then **latches off**.
- **Re-running the sequence (re-arm) resumes charging**, and with re-arming it
  reaches ~4.18 V (full).
- No 10-second watchdog service is required (charging ran 35+ minutes
  continuously without service). The factory's 5-minute stop/restart cycles are
  not needed.

## Production driver

`tracker-device/charging.py` replays the sequence and manages a state machine:

```
off ──(USB present)──▶ charging ──(full ×3)──▶ full
                          ▲                      │
                          │ (re-arm on REG00 stop) (recharge when V sags)
                          └──────────────────────┘
```

Config (`config.py`):

| Key | Default | Meaning |
|---|---|---|
| `CHARGING_ENABLED` | `False` | Master gate |
| `CHARGING_FULL_MV` | `4180` | Stop charging at this terminal voltage |
| `CHARGING_RECHARGE_MV` | `4050` | Top up when the resting voltage sags below this |

The driver is invoked from `main.py` at boot and once per loop cycle (15–120 s,
well within the 35-minute timer). `charging` is listed in `install_new.MODULES`
so both installers deploy it.

## Safety

- The charger IC is unidentified; the driver only ever replays the exact,
  bench-verified factory bytes and never invents values.
- The pack's S-8261 protector (4.28 V overcharge / 3.0 V over-discharge) and
  `battery.py`'s 3.40 V shutdown are the hardware/software backstops.
- Do not raise REG02 to chase a higher voltage without first identifying the IC
  and its actual voltage setpoint.

## Repro tools

- `docs/audit_factory_charger.py` — offline emulator of the factory task (prints
  the register sequence).
- `tracker-device/bench_charge_enable.py` — read-only GPIO30 test.
- `tracker-device/bench_charge_replay.py` — one supervised replay of the sequence.
- `tracker-device/bench_charge_soak.py` — long unsupervised-charge observation.
- `tracker-device/bench_charge_rearm.py` — re-arm test (proved full charge).
