# ZX910 USB charging investigation

## Battery-free factory reference reboot loop

Passive USB DIAG capture showed successive connections at 3.49, 11.17, 18.86 and 26.55 seconds. Application uptime restarted near 1617 ms on each connection and ended near 7195 ms on the three complete passes. Module samples were 4189–4200 mV before the interruption, with no cell attached. A second capture with 256-byte reads recovered charger startup at 7193 ms, ID 55 (0x37) and fan54015_sw_reset at 7195 ms. No full register dump was emitted in either capture.

In the saved image the GPIO30 high requests at 0xA6B5B6 and 0xA6B5C0 precede the reset log at 0xA6B5D4. The charger reset write helper follows at 0xA6B5DE. The message alone cannot prove the write completed. Sensor initialization and data-call startup also overlap. Power interruption is plausible but no rail waveform or reset cause was measured. The failure occurs before the first scheduled charger watchdog service. Avoid replaying this setup on a USB-only board. No commands or settings were sent during these captures.

## Battery-free QuecPython tracker 2129

The owner reported steady 4.19 V at the empty battery pads. The module reported 4173–4181 mV before the GPIO30 trial. With GPIO40 high, all single-byte reads gave the same snapshot at 0, 10, 25, 35 and 45 seconds without application charger watchdog writes.

    D0 30 8E 37 01 04 41 00 20 00 00 2D 31 35 39

On this battery-free unit only, a RAM test drove GPIO30 low for about four seconds. Eight pin reads returned zero. Module supply was 4176–4183 mV, with all 15 registers unchanged. The test released GPIO30 to input without pulls, read 4178 mV and the same snapshot, then confirmed tracker startup after soft restart. No high drive or charger programming was attempted. The initial GPIO30 level is unknown.

The D0 status appears even with no cell and cannot demonstrate charging current. The observed REG02 field is 35 and REG06 low nibble is 1. The FAN54015 reference tables 3 and 10 would correspond to 4.20 and 4.22 V respectively. Agreement with the unloaded meter reading does not validate the register map. The 0635 comparison changes both board and battery state. A battery-free factory reference would help separate boot behavior from pack effects.

## QuecPython qualification tests on 0635

### Independent worker timing with virtual outputs

`python -B tracker-device/bench_charger.py --virtual` ran the worker in a separate QuecPython thread in RAM on 0635. Supply was 3607 mV. The virtual driver recorded ticks 563786, 573786, 583786 and 593787 ms while the foreground slept in four-second blocks. Cancellation simulated USB loss. The simulated pin sequence was high, low, high. Startup was confirmed afterward. The thread used a fake identity, pack, USB state and driver. It did not drive pin 30 or access the charger. The normal profile lookup still rejects 0x37.

The accelerated host test checked 241 cycles, 30 services per cycle, a 2-second gap, detach, late service and exceptions. This does not verify hardware watchdog expiry, actual USB detection, scheduling under GNSS/network load or sleep, or cell safety. No production startup hook was added.

### Installed low-voltage protection on 0635

The later USB update supersedes the older inspection below. Only battery.py and main.py were patched on the device, preserving its existing percentage calculation, telemetry and configuration. The original files are in tmp/tracker-updates/0635/20261224-140702-493704. Both replacements passed byte-for-byte readback. The tracker had no SIM and startup was confirmed. The installed battery logic in RAM called a recorder once at sustained 3400 mV, and did not trigger on recovery from 3399 to 3401 mV or the live supply of 3614–3615 mV. Both startup and runtime hooks were present. Physical shutdown and off-state drain were not tested. A standard full application update will also install other workspace changes.

### GPIO30 and charger timer on USB removal

On a high wake input 4 the factory handler calls 0xA6B4C0 at boot or on a later event. If active it clears its running flag, calls the stop routine and requests task deletion. The offline emulator invoked that helper at the first timer delay and observed REG01 bit 2 being set, factory GPIO1 (Python GPIO30) requested high, then the task exit request. The low-input path calls 0xA6B4E8, which tears down any active task before creating a fresh one. This supports an enable/disable role but cannot prove pin voltage, hardware timeout or safe charging. The app's 60-second sleep intervals are too long to reproduce the factory 10-second service schedule using only its normal watchdog callback.

### Follow-up after factory USB decoding

Two read-only REPL sessions confirmed USB present and module readings of 3622–3628 mV. Both ended with a soft restart and a startup banner. The installed main.py (38780 bytes) and battery.py (969 bytes) differ from the workspace and lack its battery.check and 3400 mV shutdown logic. Installed gnss.py and led.py match the workspace after newline normalization. None of the four files explicitly references GPIO30 or GPIO40.

The live machine.NormalIO and machine.AONIO objects are integers. Pin.read and Pin.get_dir are instance methods. No existing GPIO30 handle or non-configuring read was found. The bench bus-power threshold was not met, so no new peripheral or charger state is inferred from these checks. No application files were written.

### Datasheet checks in RAM

The first attempt stopped at 3647 mV. On the next run the module reported 3646 mV. The bench utility now permits CPU-only checks above 3500 mV while retaining the 3650 mV minimum for bus power. Nine synthetic limit vectors passed and the sequencer rejected a simulated 0x37 ID. Both restarts were confirmed. No new I²C samples, charge activation or battery current measurements were made. The bench thresholds are software precautions.

The sequencer requires a verified CC/CV envelope, fresh cell voltage, signed battery current and temperature before configuration, before enable and during each service. The 3400 mV floor excludes low-voltage recovery. No driver supplies these measurements yet. These checks cannot replace autonomous hardware protection.

The offline emulator seeded with the earlier 15-byte snapshot recorded voltage field 48, current field 0, termination field 0 and IO_LEVEL 0 before the first low request. Under the [FAN54015 reference only, tables 3, 5 and 6](https://www.onsemi.com/pdf/datasheet/fan54015-d.pdf#page=17), the requested voltage would decode to 4.44 V before any clamp. The 37.4 mV current sense threshold divided by 56 mΩ would imply about 668 mA if R056 is the sense resistor. This is a hypothetical current setting, not the delivered current. Neither the part nor the resistor connection has been established. Do not map these fields to the actual board without an independent check.

The supplied 803040 specification gives charging limits below. The previous 4.22 V meter reading cannot establish the factory controller's regulation limit.

The subsequent RAM test used ChargerReader at 0x6A. At a reported module supply of 3693 mV, two individual-byte sweeps two seconds apart returned identical REG00–0E values, each followed by a matching REG03 check.

    C0 48 C2 37 00 04 79 00 00 00 00 2D 31 35 39

REG0B–0E equal four times the register index plus one. No verified part documentation explains this pattern. Do not use it to infer identification or limits. The test confirmed the absence of a profile for 0x37, forced lookup off for the sequencing check, closed I²C and confirmed tracker startup. No charge control or current measurement was performed.

### Battery specification and applicability

BatteryDatasheet.pdf, approved 2016-07-17, matches the photographed XW label in model (803040), nominal voltage (3.7 V) and capacity (1000 mAh). The cover and page 8 name different companies. Confirm the exact pack revision and installed protection board with the battery supplier.

* Page 3, sections 3.3–3.10 specify CC/CV at 4.20 V (+30/−20 mV), 500 mA standard and maximum continuous charge, 20 mA termination and 0–45 °C charging. Include component tolerances in the limits. No cell temperature input is shown on the two-wire pack drawing. Verify a suitable temperature measurement path before charging.
* Continuous discharge is limited to 500 mA. Verify radio load peaks against a separate pulse rating. Page 3 gives −20 to 60 °C for discharge, page 9 gives −10 to 60 °C. Use the narrower range pending clarification. The software shutdown threshold of 3.40 V is above the specified 2.7–3.0 V discharge endpoint.
* Pages 6–7 specify an S-8261 G3J protector and ECH8601 MOSFET. Typical trips are 4.28 V and 3.00 V. These are backup thresholds. The [ABLIC G3J variant](https://www.ablic.com/en/semicon/datasheets/power-management-ic/lithium-ion-battery-protection-ic/s-8261/) lists 1.2 seconds for overcharge detection, while page 6 gives 1.2 milliseconds. Confirm the units and board population. This protector does not identify the ZX910 charger at 0x6A.

### Cross-check of the extended snapshot

The two possible ID positions below are hypotheses tied to different register layouts. The factory software reads REG03 for identification. Its diagnostic loop reads through REG0E without establishing that every address is implemented.

| Candidate | Comparison with 0635 |
|---|---|
| [SGM41512, p. 38](https://www.sg-micro.com/rect/assets/f3a68311-b70a-4a49-b161-30fa253fc690/SGM41512.pdf#page=38) | REG0B = 0x2D fits the 001011xx pattern, but the [address on p. 32](https://www.sg-micro.com/rect/assets/f3a68311-b70a-4a49-b161-30fa253fc690/SGM41512.pdf#page=32) is 0x6B. The tracker responded at 0x6A. |
| [SGM41513/A/D, p. 45](https://www.sg-micro.com/rect/assets/58a4fe4d-da1d-49a3-b312-5664211d9016/SGM41513_SGM41513A_SGM41513D.pdf#page=45) | REG0B bits 6–3 are 0101 on 0635. These variants specify 0000 or 0001. |
| [TI BQ24157, p. 28](https://www.ti.com/lit/ds/symlink/bq24157.pdf#page=28) | Read-only REG03 is 0x50 or 0x51, inconsistent with 0x37. |
| [SGM41517, pp. 20, 28](https://www.sg-micro.com/rect/assets/99bef4db-3ac8-48b3-ae2a-74adb683e5d8/SGM41517.pdf#page=20) | REG03 is 0x51. Reads beyond 0x08 should return 0xFF, unlike the individual reads on 0635. |

Best independent evidence would be a ZX910 board revision and charger BOM line, or a legible package mark and pin layout for the IC next to the inductor and R056. The address-dependent pattern alone cannot establish whether those four registers are implemented.

Two RAM-only runs of [bench_charger.py](../tracker-device/bench_charger.py) measured module supplies of 3702 and 3701 mV respectively. Each read REG03 twice as 0x37, returned “unsupported controller or pack” and confirmed the tracker startup banner after a soft restart. The test asserts GPIO40 for bus access. It issues no GPIO30 commands or charger register writes. Blocking a software request cannot confirm the physical charger is off.

[charger.py](../tracker-device/charger.py) implements the sequencing logic only. The production profile lookup always returns None. There is no physical driver, on-device scheduling or installer integration. [test_charger.py](../tracker-device/test_charger.py) supplies a simulated driver for setup, verification, watchdog and failure testing. One simulated cycle stops after 30 services without automatic restart. The 11-second late-service threshold is a test policy, not a verified chip specification. A stalled interpreter cannot perform a software stop until it runs again.

Before hardware integration, qualify the controller and pack, verify an independent hardware cutoff and timeout, and implement measured disable feedback, temperature and current limits, readback, and fault handling. The blocking GPS/network loop is unsuitable for guaranteed ten-second service.

## Offline fault tests of the saved factory charger task

Run `python -B docs/audit_factory_charger.py` with the local AP image and Unicorn 2.1.4. The [audit](audit_factory_charger.py) checks the image digest and executes the original Thumb instructions from 0xA6B548, including the register update helper. It replaces I/O, delays, logging and task exit with local callbacks. No serial connection is used. The register model starts with the seven observed Python bytes and zeroes for the remaining bytes. It does not model reset, hardware locks, charging, elapsed time, or concurrent USB events.

* With successful simulated writes the task requested 241 low transitions and 241 stops with a high request after each stop. It entered the timer service block 7,230 times. Each cycle had 30 delay calls with argument 10 and one with argument 2 after stopping.
* With REG03 forced to 0xFF the task still requested low during the first cycle.
* With every low-level write callback returning −1 without changing stored bytes, 15 writes failed before the first low request. All 47 writes in that cycle failed. This tests software control flow only. It does not establish hardware behavior on an I²C error.

For a future driver, keep the hardware disabled on an unknown ID, communication failure or unverified configuration. Verify the actual disable state and hardware limits independently. The integer 500 in the saved task is a requested value, not evidence of delivered current.

## Factory reference tracker

### USB diagnostic path

#### Verified factory readbacks

The only 24157 reference found in the saved application strings is the function name at AP offset 0x254DB9. The part number TQ24157 remains unverified. Treating it as a spelling variant of TI BQ24157 conflicts with that device's read-only ID.

The offline audit now checks first-cycle ordering against the saved instructions. There are 15 attempted register writes before the low pin request, then a REG01 read-modify-write and the entire 15-register dump before the first scheduled timer service. Thus that service cannot explain startup D0. The simulated REG01 passes through C8 before returning to 48, illustrating why matching snapshots cannot prove equivalent setup. The simulated REG06 ends at 7C, unlike either factory sample. The model lacks chip-specific reset and lock behavior. GPIO30 remains plausible but sufficiency is unproven. Neither dump measures charge current.

Two complete sets of line 200 messages from fan54015_dump_regs were decoded in a 335-second passive capture. Each contained all indices in order. The USB gap at byte 3499776 and subsequent uptime rollback separate the runs. Physical device continuity across the gap is unknown. Each time is milliseconds since that startup.

| Source | REG00 through REG0E |
|---|---|
| Factory after cycle restart, 311910–311928 | `C0 48 C2 37 00 04 7D 00 00 00 00 2D 31 35 39` |
| Factory startup after gap, 7213–7231 | `D0 48 C2 37 00 04 79 00 00 00 00 2D 31 35 39` |
| Earlier QuecPython 0635 | `C0 48 C2 37 00 04 79 00 00 00 00 2D 31 35 39` |

Both runs logged sprdchg_tq24157_cur2reg cur=600 then reg_val=0. The saved image starts with 500 and floors the logged intermediate value at 600 at 0xA6B68E–0xA6B6A6. Neither is a measured current. Register 06 differs across factory dumps, so 7D is not a reproducible requirement. REG00 bit 4 is the only difference between the second dump and 0635. The [FAN54015 reference, p. 28](https://www.onsemi.com/pdf/datasheet/fan54015-d.pdf#page=28) treats this as status. No evidence supports writing it or inferring GPIO state from it.

The battery task reported 4232 mV before the gap and 4265 mV after it. These readings exceed the pack specification's 4230 mV upper bound and require independent verification. The diagnostic messages are firmware readbacks, not measured cell voltage, charge current or a trace of physical I²C traffic.

Update: [the local decoder](decode_charger.py) recovers OpenCPU application strings directly, without a database. Earlier unsuccessful byte-aligned searches below are historical. The observed bitstream is MSB-first with a two-bit 10 prefix on each 32-bit data word. The logger header matches 0x68007800 plus padded byte count. Unpack payload words little-endian, skipping long runs of ones ending with a zero between words. Only accept complete NUL-terminated messages. These rules cover the observed text channel only. See [synthetic tests](test_decode_charger.py).

Use `python -B docs/decode_charger.py PATH` for a local binary recording or `--listen` for passive DIAG. Keep captures private as they can contain unrelated tracker data. The summary only displays selected numeric messages. A register report requires consecutive indices 0 through 14 within five seconds without a timestamp rollback.

The factory modem returned BETA0123 and the query form of AT+ECPCFG reported logCtrl 2, logBaudrate 3000000 and logPortSel 0. Passive DIAG reads included 159936 bytes over 13 seconds at 115200 and 155904 bytes over 12 seconds at 3000000. No readable charger dump was recovered. No raw diagnostic stream was saved. Neither GPIO30 nor logging settings were changed.

The saved AP image identifies EC718PM_SW_V001.017.pp10.020. Its EPAT log-version handler at 0x8E2B6C uses 0x8D44C4 to return the string 0x0f52511d (decimal 257052957). This is from the backup, not a live database-version reply. None of six local comdb.txt headers matched. The OPEN-SDK startup path loads a trace callback at 0xA5D104. The apparent platform logger at 0x936350 formats text and calls the same logging entry at 0x2580 used by the version handler. Delivery of application logs over DIAG is still unconfirmed.

Use [Quectel's EPAT guide](https://forums.quectel.com/uploads/short-url/qmQwen9kPAr4DKD4EnzFMtSw2Jq.pdf#page=11) and match the live UE version to the supplied database. Confirm that OpenCPU application traces are included. Filter for charger_task, fan5405initvendor_id, charge count and the indexed data dump. A decoded dump would show firmware-reported register values after setup. It would not record the raw I²C exchange, prove GPIO voltage or measure charging current.

The owner reports months of successful factory charging. The reference pack measured 4.22 V during the USB session and 4.04 V ten minutes after USB removal. The 180 mV drop includes any relaxation and tracker load. It cannot quantify charging current.

The owner reports the same battery type as the other trackers. On the 20 V DC range the [UT33B+ specification](https://meters.uni-trend.com/product/ut33plus-series/) gives ±(0.5% of reading + 2 counts), about ±0.041 V at 4.22 V. This single measurement cannot distinguish 4.20 V from a modest overshoot or establish the charge setpoint.

On the reference unit COM12 returned EG800ZEU_LA and EG800ZCN_LAR01A01M04_OCPU_BETA0123 to ATI. This matches the saved factory image's modem string. COM10 returned +DEVICETYPE=0 and OK to AT+DEVICETYPE?. This confirms a working factory command interface. The exact application revision remains unverified. Keep this tracker on its current firmware for comparison.

The owner saw steady red on the large LED with USB connected. In the saved image the battery task calls the RGB routine at 0xA782C8. When its display conditions are met, the comparison at 0xA70E8A selects red through 99% and green above 99%. The voltage table at AP offset 0x29D3A8 starts at 4268 mV. This is an estimator entry, not a charger limit. Neither color verifies current or termination. Do not use green as the test endpoint for an unverified cell.

Both AT+CBC forms returned ERROR on COM12. A 35-second passive capture on COM11 yielded 501312 binary bytes without recognizable battery or register logs. COM10 and COM13 were silent during that interval. The saved AT+POWER handler checks for an assignment at 0xA7B36C. It was left untouched. No live charger register, GPIO30 level or cell voltage was obtained on this unit.

## Factory pin table and live results on 0635

The owner confirmed that masks 1, 2, 4 select red, green, blue respectively. [Test Large LED.bat](../Test%20Large%20LED.bat) repeats the bench sequence in RAM. After a five-second lead-in it runs six cycles for two seconds per color.

These results supersede the earlier bus failures below. The factory application at 0xA5CFDE registers 43 ten-byte records starting at AP offset 0x250700 (execution address 0xA50700). The first three bytes are module pin, chipset pad and QuecOpen GPIO. The lookup at 0x933664 compares byte 2 and returns byte 1. Use byte 0 with [Quectel's EG800Z Pin table](https://developer.quectel.com/doc/quecpython/API_reference/en/peripherals/machine.Pin.html) to translate into Python.

| Factory GPIO | Module pin | Python GPIO | Evidence |
|---|---|---|---|
| 23 | 100 | 40 | Factory high at 0xA7593C before bus init. Enables communication with 0x26 and 0x6A on 0635. |
| 36 | 78 | 37 | Factory high at 0xA759CA. With GPIO40 high this makes 0x45 respond. |
| 8, 9 | 66, 67 | 23, 24 | SDA, SCL on I2C0 group 1 |
| 1 | 22 | 30 | Factory charger control low at 0xA6B7D2 and high at 0xA6B4AE. Untested in Python. |
| 25, 26, 27 | 16, 25, 20 | 36, 17, 28 | Existing yellow, red and blue indicators |
| 38 | 51 | 7 | Existing GPS enable |

Repeated standard and fast mode readings with GPIO40 high returned 0x13 at 0x26 register 1 and 0x37 at 0x6A register 3. The latter has vendor bits 001, inconsistent with FAN54015 vendor bits 100. Do not assume compatible voltage or current settings. No charger registers or GPIO30 were written.

GPIO40 alone left 0x45 unresponsive. With GPIO37 also high, register 0 returned 0x09 repeatedly. Channel enable register 0x30 read back 1, 2 and 4 in sequence. The test reset the LED driver and released GPIO37. USB disappeared on two earlier attempts when GPIO40 was deasserted around a VM restart. Keeping it high through the restart allowed the watchdog banner to return. Post-reset pin retention and standby current remain unverified. Avoid cycling GPIO40 as a power-saving measure.

## Tracker ending in 0635

### Live charger registers with the bus enabled

Three [WAKEUP4](https://developer.quectel.com/doc/quecpython/API_reference/en/syslib/pm.WakeUp.html) samples with pulls disabled returned 0 while USB status was 1. This matches the factory start condition. A final two register snapshots also matched the table below. No unplugged transition or GPIO30 level was measured. The tracker restarted and printed the watchdog banner.

The supplied cell label reads XW 803040, 3.7 V nominal, 1000 mAh. It gives no maximum charge voltage or permitted current. The charger at address 0x6A returned the same first seven bytes across four samples and two subsequent extended reads. USB status was 1 and supply readings were 3763–3770 mV during these dumps.

| Register | Value | Observation |
|---|---|---|
| 00 | C0 | Under FAN54015 conventions, status 00 means ready, fault 000 means no indicated fault. |
| 01 | 48 | Bit 2 is already clear. A separate hardware disable input could still prevent charging. |
| 02 | C2 | Bits 7–2 contain 0x30, matching the factory task constant. FAN54015 Table 3 saturates at 4.44 V for this code. The actual setpoint is unknown. |
| 03 | 37 | Vendor mismatch prevents treating the FAN54015 register map as authoritative. |
| 04, 05, 06 | 00, 04, 79 | Raw values only. The factory code attempts 0x7C for the safety fields of register 06. |

The [onsemi datasheet](https://www.onsemi.com/pdf/datasheet/fan54015-d.pdf) describes the independent disable input on page 24 and status, control and vendor fields on pages 28–29. The Python app omits the factory GPIO30 enable sequence and timer service. The control pin's electrical level, actual charge current, identity of the IC and cause of the observed register values are unverified. No charge settings were written.

The meter showed about 3.78 V after ten minutes on USB. On the bench, USB status was 1 and module readings ranged from 3778 to 3784 mV. This does not establish battery current. The prior power-down reason was 1 (normal according to the [Quectel Power API](https://developer.quectel.com/doc/quecpython/API_reference/en/peripherals/misc.Power.html)). This is a different device from the one measured at 1.06 V.

On I2C0 group 1, three attempts each at 0x6A and 0x6B register 3 and 0x45 register 0 returned −1 with unchanged buffers. No charger status was available. GPIO24 and GPIO23 read low without pulls, rose with temporary weak pull-ups and returned low after removal. This matches 0461. Verify peripheral supply and bus pull-up power before attempting any charger configuration.

The nine Python files installed at inspection had no application low-voltage shutdown. The installed linear estimator reports 20% at 3240 mV. The integer-truncated LED threshold first triggers below 3252 mV on a falling voltage. It only selects the fast red warning when USB is absent.

The follow-up test verified SIM status 0 and ran the updated battery module in RAM. At 3777 mV it reported 52% and continued. At a simulated 3390 mV it called a recording callback once. The test did not power down the module or modify the installed files. USB remained present at 3776–3783 mV and the three ID checks still failed. The original app restarted with its watchdog enabled.

## Application low-voltage protection

The updated code in the workspace checks the measured supply at startup before GNSS initialization and at existing watchdog service points, even when the watchdog is disabled. It checks again at the first service point after 15 seconds. Sleep intervals of up to 60 seconds and blocking operations can delay checks. No additional timer, thread or persistent voltage history is required.

Below 3650 mV the tracker skips heartbeat Wi-Fi scans. Below 3500 mV it also skips orbit downloads. Three valid readings at or below 3400 mV, separated by one second, trigger shutdown even on USB. Failed reads or recovery above the threshold cancel confirmation. The application stops its watchdog, attempts to turn off GPS and LEDs, and calls Power.powerDown(). If the call returns it retries every ten seconds without resuming tracking.

These are initial application thresholds. Verify real power-off, off-state current and USB restart behavior on a bench supply before relying on them. The application cannot protect against battery drain while the module is off or establish whether the pack has independent protection.

## Connected tracker ending in 0461

QuecPython reported USB present throughout seven readings spaced ten seconds apart. Module supply readings in mV were 4011, 4012, 4016, 4012, 4016, 4014 and 4012. Tracking was paused for these readings. They cannot establish the direction of battery current.

On I²C channels 1 and 0, reading register 3 at 7-bit address 0x6A returned −1 in both standard and fast modes. With a 5 ms read delay, standard mode returned −1 at both 0x6A and 0x6B on both channels. The buffer retained its initial 0xA5 value. No chip ID, status or fault was obtained. No charger registers or GPIO outputs were programmed. After the final VM restart the tracker logged HTTP 200.

## EG800Z bus follow-up on 0461

The owner confirmed AC23 is also present on this unit. The [Quectel I²C table](https://developer.quectel.com/doc/quecpython/API_reference/en/peripherals/machine.I2C.html) for EG800Z maps pins 67/66 to `I2C(I2C.I2C0, I2C.STANDARD_MODE, 1)`. Default group 0 routes to 81/80. I2C1 routes to 57/58. The [GPIO table](https://developer.quectel.com/doc/quecpython/API_reference/en/peripherals/machine.Pin.html) maps 67/66 to GPIO24/23 respectively. Python GPIO23 is SDA. Do not treat it as a factory power enable.

Group 1 was accepted. All 18 AW2023 ID reads failed with −1 and unchanged buffers across two speeds and 0, 1 and 10 ms delays. A further group 1 check also failed at 0x6A register 3 and the candidate accelerometer addresses. Previous default-group errors alone could not establish failure on pins 67/66.

As floating inputs SCL and SDA read low. With both weak pull-ups selected, both read low at 1 ms and high after another 10 ms. Individual pull-ups did not reliably bring the corresponding line high. A slow software transaction starting with both high failed to release SCL high before completing the address. No ACK determination was possible. Both inputs were returned to floating and the restarted app received HTTP 200.

Check the peripheral supply and the pull-up rail with a meter or scope before attempting any enable sequence. An unpowered rail is plausible. Digital input samples alone cannot identify the fault or determine voltage.

## Board photos

The module in 6211.jpg reads EG800Z-EU and its IMEI appears to end in 0495. The board edge appears to read ZX910-MB-01-260326. A live ATI and AT+GSN check identified the USB unit as EG800ZEU ending in 0461. Keep these observations separate until the PCB revisions are compared.

Neither photo resolves the charger marking or the cell voltage rating. The white QR label on the SIM side carries a different number from the modem. Use the module label for comparison with AT+GSN. Useful close-ups include the component strip immediately left of the SIM holder in 6210.jpg, the battery connections and the entire printed side of the cell.

### Hand-read component markings

The corrected LED-side marking `AC23 / AAM7` matches the AW2023DNR diagram (`AC23` over a four-character manufacturing code). The factory LED driver uses 7-bit address `0x45`. To check the bus without changing charger settings, read register `0x00` and look for repeated successful reads of `0x09`. See the [AW2023 datasheet, pages 2 and 14](https://datasheet.lcsc.com/datasheet/pdf/9430e5da35f7279a291235190bd97521.pdf?productCode=C401014). Earlier failed reads on 0461 do not identify the chip on the photographed unit.

The corrected resistor marking `R056` indicates 56 mΩ (0.056 Ω) per the [Kamaya marking table](https://www.kamaya.com/uploads/1/2/4/4/124472641/kamaya_catalog_2022.pdf#page=29). Its connection to the charger sense pins remains unverified. Other reported markings are `33233`, `C I05` or `L05`, `BBEY` and an unmarked part. The charger and accelerometer models remain unresolved.

## Factory AP image

Addresses below use the original AP image mapped at 0x800000.

- At 0xA711C0 the charge handler reads QuecOpen wakeup input 4 at startup and again after events. Low starts the charger task via 0xA6B4E8. High calls the stop path at 0xA6B4C0.
- At 0xA6B548 the task reads register 3 via 0xA6216A and 0xA60F40, which call ql_I2cRead on bus 1 at 0x6A. It logs the result and continues without checking for a matching ID. This firmware alone cannot identify the installed part.
- The task initializes QuecOpen GPIO 1, configures registers through 0xA689B8 and drives GPIO 1 low at 0xA6B7D2. It periodically services register 0 bit 7. The stop routine at 0xA6B480 sets register 1 bit 2 and drives GPIO 1 high.
- Factory startup configures pins 67 and 66 for I²C. The RGB LED and motion sensor probes previously failed on both Python channels too. Check shared bus routing, pull-ups and peripheral power before assuming any particular part is absent.

## Controller identification and passive GPIO30 checks

The reported BBEY marking and the I²C target at 0x6A have not been electrically linked. Register 03 repeatedly read 0x37 (0011 0111). No verified part matches both clues.

| Candidate | Comparison |
|---|---|
| [MPS MP2151GTF-15, p. 2](https://www.monolithicpower.com/en/documentview/productdocument/index/version/2/document_type/Datasheet/lang/EN/sku/MP2151#page=2) | The diagram uses BBE plus a year-code placeholder Y. This six-pin regulator has no I²C interface. |
| [onsemi FAN54015, pp. 29–31](https://www.onsemi.com/pdf/datasheet/fan54015-d.pdf#page=29) | Register 03 vendor bits 100 disagree with 001. |
| [ETA6937, p. 9](https://www.eta-semi.com/wp-content/uploads/2022/03/ETA6937_V2.2.pdf#page=9) | Register 03 is 010 10 100 (0x54). |
| [Prisemi PSC5415E](https://www.prisemi.com/pdf/1ldccdxp/PSC5415E.pdf) | Mark P15E, vendor bits 111. |
| [HL7005, p. 19](https://www.denovocn.com/sites/default/files/datasheets/halo/HL7005.pdf#page=19) | REG03 default 0x41, vendor bits 010. |
| [AW32207, p. 30](https://uploadcdn.oneyac.com/attachments/files/brand_pdf/awinic/7D/3A/AW32207FCR.pdf#page=30) | REG03 default 0x43, vendor bits 010. |

### Factory current selection

The saved image logs REG03 at 0xA6B588–0xA6B5A4 without requiring a matching vendor. A second read at 0xA6B6B6 tests only the bottom three bits against 4 for current selection. With 0x37 and the initial current request of 500 at 0xA6B55A, the branch at 0xA6B6CC selects code zero. This is an encoded setting, not a measurement of zero current. The code then selects REG01 bits 7–6 = 01 and clears REG07 bit 3. This resembles [ETA6937 input limit selection, pp. 10–11](https://www.eta-semi.com/wp-content/uploads/2022/03/ETA6937_V2.2.pdf#page=10), despite its different ID. The observed Python REG01 = 0x48 already agrees with that final input selection and enable bit. REG06 differs from the attempted factory setting. No live factory readback establishes which writes stuck.

The live modem ending in 0635 responded to AT and AT+GSN. Command discovery, GPIO status and format queries, and AT+IFC? returned ERROR. No pin was initialized, no controller register was written and no reboot was requested in this check. The sampled physical GPIO30 level remains unknown.

The [EG800Z UART table](https://developer.quectel.com/doc/quecpython/API_reference/en/peripherals/machine.UART.html) also lists physical pin 22 as UART2 CTS. The [GNSS initializer](../tracker-device/gnss.py) opens UART2 with flowctl=0. The alternate function alone does not establish a pin conflict. The documented [Pin constructor](https://developer.quectel.com/doc/quecpython/API_reference/en/peripherals/machine.Pin.html) selects direction and pulls, so it is unsuitable for an observation that must preserve the existing pin configuration.

## Does GPS take over the charging pin?

The owner clarified that 4.20 V was the seller's estimate. The 3.7 V, 1000 mAh pack has no verified full-charge voltage or permitted charge current. Neither the seller's estimate nor a controller register establishes the battery rating.

### Original firmware

* The GPS open routine at 0xA6A710 raises factory GPIOs 37 and 38 (module pins 50 and 51, Python GPIO6 and GPIO7). Only GPIO7 has a verified GPS power role on the Python tracker. GPIO6's load is unknown.
* At 0xA6A74A–0xA6A7B6 it builds the pin record `01 12 01 11 01 00 FF 00 FF` and calls ql_uart_pin_init. The factory pin translator at 0x8D57EC and 0x8E44A0 uses the first byte of each pair as a physical pin. Only 18 and 17 are selected. Pins 22 and 23 are absent. The DCB bytes are `00 C2 01 00 08 01 00 00 01 00 00 00` (115200 baud, 8 data bits, one stop bit, no parity, no hardware flow control). The UART open path at 0x932AB2 checks byte 7 for flow control. Factory port 1 and Python UART2 refer to the same TX/RX pair.
* The separate charge handler launched at 0xA75D32 starts a charger task when wake input 4 is low. That task explicitly drives factory GPIO1 (pin 22, Python GPIO30) high during setup and low after configuration. GPS open never requests this GPIO. The order of task execution can vary.

### Live comparison on 0635

The installed gnss.py opens UART2 at 115200 8N1 with flowctl=0, and drives GPIO7. The test interrupted startup after the watchdog banner and verified the GNSS UART object was unset. On I2C0 group 1 with GPIO40 high, registers 00–06 returned `C0 48 C2 37 00 04 79` twice per state with GPS off, GPS power only, UART2 open, UART2 closed and UART2 reopened. The open UART had 369 bytes available. USB stayed present. No GPIO30 configuration or charger writes were issued.

The longer repeat sampled at 0, 2, 10, 20, 33 and 38 seconds in each phase. All 18 snapshots matched the seven bytes above, with USB present throughout.

| Phase | Module supply | UART observation |
|---|---|---|
| GPS off before gnss.init | 3754–3760 mV | No UART object |
| GPS on, UART2 open | 3750–3757 mV | Received data from 2 seconds onward |
| GPS still powered, UART2 closed | 3750–3757 mV | Port closed |

The app restarted and logged `[wdt] disabled` before and after the repeat. The test used a software restart. Charger register readings cannot reveal whether the physical CTS signal changed without affecting status. A direct measurement of pin 22 or charge current is still needed to exclude that possibility. Leave flow control off.

## 4.20 V charging assessment

On 0635 four individual-register passes across standard and fast modes reproduced the same seven bytes, with USB present and module supply 3747–3752 mV. Two sequential seven-byte reads returned C0 followed by six FF bytes. Use one register per read. The tracker restarted after this check. GPIO30 and charger registers were left untouched.

The following comparisons use the [onsemi FAN54015 reference](https://www.onsemi.com/pdf/datasheet/fan54015-d.pdf) to test a hypothesis about the board. They are not settings for the unidentified part.

* Table 3 maps the observed REG02 field to 4.44 V. Table 10 maps REG06 bits 3–0 = 9 to 4.38 V. Page 22 says a clamped setpoint should read back at the safety limit. The two readings disagree with that behavior. REG04 bit 3 also reads zero where Table 23 specifies a fixed one.
* REG05 bit 3 and REG01 bit 2 both read zero. Under Table 23 this would imply a low DISABLE input and enabled CE logic. This weakens the theory that driving GPIO30 low alone would start charging. It does not measure GPIO30 directly.
* The factory task drives the control high, issues a reset-related write to REG04 at 0xA6B5DE, then attempts safety fields at 0xA6B5EA and 0xA6B5FC. A FAN54015 would lock safety settings after a non-safety write. The task later drives the control low at 0xA6B7D2, clears REG01 bit 2 at 0xA6B7E6 and services the timer at 0xA6B82E. Never replay this sequence as a substitute for the actual part specification.
* A nominal target of 4.20 V with a possible +1% error reaches 4.242 V. For a hard 4.20 V ceiling, account for worst-case regulation error, transients, temperature, sensing error and independent cutoff tolerance. The reference part's accuracy on page 5 cannot be assumed for this board.

Before enabling on a real cell, use a battery simulator capable of sinking charge current in place of the pouch. Verify disable polarity and default state, charger voltage and current limits, termination, and behavior on USB insertion, reset, firmware stall and timer expiry. Measure at the battery terminals with independent instrumentation. If the controller and safety bounds remain unknown, use a qualified charger with a known protection path instead. Software voltage polling alone cannot enforce a hardware ceiling.

## Next checks

Compare battery voltage with USB disconnected under similar load and after the same rest interval before and after a supervised USB session. A USB meter measures total input current including the running tracker. Direct battery current or a verified charger status is stronger evidence.

The manufacturer reports no schematic. Identify the charger independently and verify the cell specifications before a live charging test. Check GPIO30 and battery current using a suitable bench fixture. The [onsemi FAN54015 datasheet](https://www.onsemi.com/pdf/datasheet/fan54015-d.pdf) describes timers on page 18 and register definitions on pages 28–30. See also [Quectel I²C API](https://developer.quectel.com/doc/quecpython/API_reference/en/peripherals/machine.I2C.html).
